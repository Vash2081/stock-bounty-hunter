"""Stock Watcher: checks products in the background and serves a dashboard.

Run:  python app.py     then open http://localhost:5000
"""
import logging
import random
import sqlite3
import sys
import threading
import time
import tomllib
from pathlib import Path

from flask import Flask, abort, jsonify, request, send_from_directory

import checkers
import notify

BASE = Path(__file__).resolve().parent
CONFIG_PATH = BASE / "config.toml"
DB_PATH = BASE / "watcher.db"

MIN_INTERVAL = 60          # seconds; be polite to retailers
MIN_INTERVAL_MOCK = 5
STATUSES = {"unknown", "out_of_stock", "in_stock", "in_cart", "purchased", "error"}
MANUAL_STATUSES = {"in_cart", "purchased"}   # set by you; checker won't overwrite

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("watcher")

if not CONFIG_PATH.exists():
    sys.exit("config.toml not found. Copy config.example.toml to config.toml and edit it.")
with open(CONFIG_PATH, "rb") as f:
    CONFIG = tomllib.load(f)
SETTINGS = CONFIG.get("settings", {})
NOTIF = CONFIG.get("notifications", {})
PRODUCTS = {p["id"]: p for p in CONFIG.get("products", [])}

lock = threading.Lock()
conn = sqlite3.connect(DB_PATH, check_same_thread=False)
conn.row_factory = sqlite3.Row


def init_db():
    with lock, conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS products (
                id TEXT PRIMARY KEY, name TEXT, retailer TEXT, url TEXT,
                status TEXT DEFAULT 'unknown', price REAL, error TEXT,
                last_checked REAL, last_change REAL);
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL,
                product_id TEXT, kind TEXT, message TEXT);
        """)
        for pid, p in PRODUCTS.items():
            conn.execute(
                """INSERT INTO products (id, name, retailer, url) VALUES (?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET name=excluded.name,
                   retailer=excluded.retailer, url=excluded.url""",
                (pid, p.get("name", pid), p.get("retailer", "page"), p.get("url", "")),
            )
        ids = list(PRODUCTS) or [""]
        conn.execute(f"DELETE FROM products WHERE id NOT IN ({','.join('?' * len(ids))})", ids)


def add_event(pid: str, kind: str, message: str):
    conn.execute("INSERT INTO events (ts, product_id, kind, message) VALUES (?, ?, ?, ?)",
                 (time.time(), pid, kind, message))


def get_product(pid: str):
    return conn.execute("SELECT * FROM products WHERE id=?", (pid,)).fetchone()


def interval_for(p: dict) -> int:
    default = int(SETTINGS.get("check_interval_seconds", 120))
    value = int(p.get("check_interval_seconds", default))
    floor = MIN_INTERVAL_MOCK if p.get("retailer") == "mock" else MIN_INTERVAL
    return max(value, floor)


def run_check(pid: str):
    p = PRODUCTS[pid]
    try:
        result = checkers.check(p, SETTINGS)
        error = None
    except checkers.CheckError as e:
        result, error = None, str(e)
    except Exception as e:  # never let one bad product kill the loop
        log.exception("Unexpected error checking %s", pid)
        result, error = None, f"Unexpected error: {e}"

    now = time.time()
    alert = None
    with lock, conn:
        row = get_product(pid)
        old = row["status"]
        name = row["name"]
        if result is None:
            new = old if old in MANUAL_STATUSES else "error"
            conn.execute("UPDATE products SET status=?, error=?, last_checked=? WHERE id=?",
                         (new, error, now, pid))
            if old != "error" and new == "error":
                add_event(pid, "error", f"{name}: {error}")
            log.warning("%s: %s", pid, error)
            return

        if result.name and not p.get("name"):
            name = result.name
        new = "in_stock" if result.in_stock else "out_of_stock"
        if old in MANUAL_STATUSES:
            new = old  # you said it's in your cart / bought; keep it
        changed = new != old
        conn.execute(
            """UPDATE products SET status=?, price=COALESCE(?, price), error=NULL,
               last_checked=?, name=?, last_change=CASE WHEN ? THEN ? ELSE last_change END
               WHERE id=?""",
            (new, result.price, now, name, changed, now, pid),
        )
        if changed and new == "in_stock":
            price = f" at ${result.price:,.2f}" if result.price else ""
            msg = f"{name} is IN STOCK{price}"
            add_event(pid, "in_stock", msg)
            alert = ("In stock!", msg, row["url"])
        elif changed and new == "out_of_stock" and old == "in_stock":
            add_event(pid, "out_of_stock", f"{name} sold out again")
    log.info("%s: %s", pid, new)
    if alert:
        notify.send(NOTIF, *alert)


def watcher_loop():
    next_due = {pid: time.time() + random.uniform(0, 3) for pid in PRODUCTS}
    while True:
        now = time.time()
        for pid, due in list(next_due.items()):
            if now >= due:
                run_check(pid)
                # small random jitter so checks don't land on exact intervals
                next_due[pid] = time.time() + interval_for(PRODUCTS[pid]) * random.uniform(0.9, 1.1)
        with lock:
            forced = [r["id"] for r in conn.execute(
                "SELECT id FROM products WHERE last_checked IS NULL")]
        for pid in forced:
            if pid in next_due and next_due[pid] > now + 2:
                next_due[pid] = now
        time.sleep(1)


app = Flask(__name__, static_folder=str(BASE / "static"))


@app.get("/")
def index():
    return send_from_directory(app.static_folder, "index.html")


@app.get("/api/state")
def state():
    with lock:
        products = [dict(r) for r in conn.execute("SELECT * FROM products ORDER BY name")]
        events = [dict(r) for r in conn.execute(
            "SELECT * FROM events ORDER BY id DESC LIMIT 50")]
    for prod in products:
        prod["interval"] = interval_for(PRODUCTS[prod["id"]])
    return jsonify(products=products, events=events, server_time=time.time())


@app.post("/api/products/<pid>/status")
def set_status(pid):
    status = (request.get_json(silent=True) or {}).get("status")
    if pid not in PRODUCTS:
        abort(404)
    if status not in {"in_cart", "purchased", "reset"}:
        abort(400, "status must be in_cart, purchased or reset")
    alert = None
    with lock, conn:
        row = get_product(pid)
        name = row["name"]
        if status == "reset":
            conn.execute("UPDATE products SET status='unknown', last_checked=NULL, "
                         "last_change=? WHERE id=?", (time.time(), pid))
            add_event(pid, "reset", f"{name}: reset, watching again")
        else:
            conn.execute("UPDATE products SET status=?, last_change=? WHERE id=?",
                         (status, time.time(), pid))
            label = "added to cart" if status == "in_cart" else "purchased"
            add_event(pid, status, f"{name} {label}")
            if status == "in_cart" and NOTIF.get("notify_on_cart", True):
                alert = ("Added to cart", f"{name} is in your cart. Finish checkout!", row["url"])
    if alert:
        notify.send(NOTIF, *alert)
    return jsonify(ok=True)


@app.post("/api/products/<pid>/check")
def check_now(pid):
    if pid not in PRODUCTS:
        abort(404)
    threading.Thread(target=run_check, args=(pid,), daemon=True).start()
    return jsonify(ok=True)


if __name__ == "__main__":
    init_db()
    if not PRODUCTS:
        log.warning("No [[products]] in config.toml yet")
    threading.Thread(target=watcher_loop, daemon=True).start()
    host = SETTINGS.get("host", "127.0.0.1")
    port = int(SETTINGS.get("port", 5000))
    log.info("Dashboard: http://%s:%d", "localhost" if host == "127.0.0.1" else host, port)
    app.run(host=host, port=port, debug=False, use_reloader=False)
