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

# "Needs you" alerts: what the phone notification says for each kind of problem.
ATTENTION = {
    "queue":   ("Queue is open: act now", "urgent"),
    "blocked": ("Needs you: store is blocking checks", "high"),
    "setup":   ("Needs you: fix setup", "default"),
    "error":   ("Needs you: check failing", "default"),
    "network": ("Needs you: check keeps failing", "default"),
}
NETWORK_FAILS_BEFORE_ALERT = 5   # brief outages don't need you

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("watcher")

if not CONFIG_PATH.exists():
    sys.exit("config.toml not found. Copy config.example.toml to config.toml and edit it.")
with open(CONFIG_PATH, "rb") as f:
    CONFIG = tomllib.load(f)
SETTINGS = CONFIG.get("settings", {})
NOTIF = CONFIG.get("notifications", {})
PRODUCTS = {p["id"]: p for p in CONFIG.get("products", [])}
REMIND_HOURS = float(NOTIF.get("attention_reminder_hours", 6))
CART_REMIND_MIN = float(NOTIF.get("cart_reminder_minutes", 15))

lock = threading.Lock()
conn = sqlite3.connect(DB_PATH, check_same_thread=False)
conn.row_factory = sqlite3.Row


def init_db():
    with lock, conn:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS products (
                id TEXT PRIMARY KEY, name TEXT, retailer TEXT, url TEXT,
                status TEXT DEFAULT 'unknown', price REAL, error TEXT,
                last_checked REAL, last_change REAL, error_kind TEXT,
                fail_count INTEGER DEFAULT 0, attention_at REAL, last_stock TEXT);
            CREATE TABLE IF NOT EXISTS events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL,
                product_id TEXT, kind TEXT, message TEXT);
        """)
        # Upgrade databases created by older versions
        cols = {r[1] for r in conn.execute("PRAGMA table_info(products)")}
        for col, typ in (("error_kind", "TEXT"), ("fail_count", "INTEGER DEFAULT 0"),
                         ("attention_at", "REAL"), ("last_stock", "TEXT")):
            if col not in cols:
                conn.execute(f"ALTER TABLE products ADD COLUMN {col} {typ}")
        for pid, p in PRODUCTS.items():
            conn.execute(
                """INSERT INTO products (id, name, retailer, url) VALUES (?, ?, ?, ?)
                   ON CONFLICT(id) DO UPDATE SET name=excluded.name,
                   retailer=excluded.retailer, url=excluded.url""",
                (pid, p.get("name", pid), checkers.store_label(p), p.get("url", "")),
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
    kind = None
    try:
        result = checkers.check(p, SETTINGS)
        error = None
    except checkers.CheckError as e:
        result, error, kind = None, str(e), e.kind
    except Exception as e:  # never let one bad product kill the loop
        log.exception("Unexpected error checking %s", pid)
        result, error, kind = None, f"Unexpected error: {e}", "error"

    now = time.time()
    alert = None
    with lock, conn:
        row = get_product(pid)
        old = row["status"]
        name = row["name"]
        if result is None:
            new = old if old in MANUAL_STATUSES else "error"
            fails = (row["fail_count"] or 0) + 1
            conn.execute("""UPDATE products SET status=?, error=?, error_kind=?, fail_count=?,
                            last_checked=? WHERE id=?""", (new, error, kind, fails, now, pid))
            log.warning("%s: %s", pid, error)
            if new != "error":
                return  # it's in your cart / bought; don't bother you about checks
            new_problem = old != "error" or row["error_kind"] != kind
            reminder_due = now - (row["attention_at"] or 0) >= REMIND_HOURS * 3600
            if kind == "network":
                # Only bother you once a connection problem has lasted a while
                needs_you = fails == NETWORK_FAILS_BEFORE_ALERT or (
                    fails > NETWORK_FAILS_BEFORE_ALERT and reminder_due)
            else:
                needs_you = new_problem or reminder_due
            if needs_you:
                title, priority = ATTENTION.get(kind, ATTENTION["error"])
                add_event(pid, "queue" if kind == "queue" else "attention", f"{name}: {error}")
                conn.execute("UPDATE products SET attention_at=? WHERE id=?", (now, pid))
                alert = (title, f"{name}: {error}", row["url"], priority)
            elif new_problem:
                add_event(pid, "error", f"{name}: {error}")
        else:
            alert = _apply_result(p, pid, row, result, now)
    if alert:
        notify.send(NOTIF, *alert)


def _apply_result(p, pid, row, result, now):
    """Record a successful check. Returns a notification tuple or None."""
    old = row["status"]
    name = row["name"]
    alert = None
    if old == "error":
        add_event(pid, "recovered", f"{name}: checks are working again")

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
    stock = "in_stock" if result.in_stock else "out_of_stock"
    conn.execute("UPDATE products SET error_kind=NULL, fail_count=0, last_stock=? WHERE id=?",
                 (stock, pid))
    # Compare with the last real stock reading, so a blocked check in between
    # doesn't trigger a second "in stock" alert for the same restock.
    was_in_stock = old == "in_stock" or (old == "error" and row["last_stock"] == "in_stock")
    if new == "in_stock" and not was_in_stock:
        price = f" at ${result.price:,.2f}" if result.price else ""
        msg = f"{name} is IN STOCK{price}"
        add_event(pid, "in_stock", msg)
        alert = ("In stock!", msg, row["url"], "urgent")
    elif new == "out_of_stock" and was_in_stock:
        add_event(pid, "out_of_stock", f"{name} sold out again")
    log.info("%s: %s", pid, new)
    return alert


def cart_reminders():
    """Remind you to finish checkout if something sits in the cart too long."""
    if CART_REMIND_MIN <= 0:
        return
    now = time.time()
    alerts = []
    with lock, conn:
        rows = conn.execute(
            """SELECT * FROM products WHERE status='in_cart' AND last_change IS NOT NULL
               AND last_change <= ? AND (attention_at IS NULL OR attention_at < last_change)""",
            (now - CART_REMIND_MIN * 60,)).fetchall()
        for row in rows:
            mins = max(1, int((now - row["last_change"]) // 60))
            msg = (f"{row['name']} has been in your cart for {mins} min. Carts can expire: "
                   "finish checkout, then click Purchased.")
            add_event(row["id"], "cart_reminder", msg)
            conn.execute("UPDATE products SET attention_at=? WHERE id=?", (now, row["id"]))
            alerts.append(("Finish checkout", msg, row["url"], "high"))
    for a in alerts:
        notify.send(NOTIF, *a)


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
        cart_reminders()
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
            conn.execute("UPDATE products SET status='unknown', last_checked=NULL, error=NULL, last_stock=NULL, "
                         "error_kind=NULL, fail_count=0, attention_at=NULL, last_change=? "
                         "WHERE id=?", (time.time(), pid))
            add_event(pid, "reset", f"{name}: reset, watching again")
        else:
            conn.execute("UPDATE products SET status=?, last_change=? WHERE id=?",
                         (status, time.time(), pid))
            label = "added to cart" if status == "in_cart" else "purchased"
            add_event(pid, status, f"{name} {label}")
            if status == "in_cart" and NOTIF.get("notify_on_cart", True):
                alert = ("Added to cart", f"{name} is in your cart. Finish checkout!",
                         row["url"], "high")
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
