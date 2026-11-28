# Stock Bounty Hunter — Specification

## 1. Purpose

A personal tool that watches hard-to-get products (game consoles, GPUs and other
electronics), shows their status on a local dashboard, and alerts the owner the
moment something comes in stock. The owner, or an AI shopping agent such as
Meta's Muse, then adds the item to the cart and checks out.

The goal is to give one person a fair chance at retail restocks, not to compete
with scalper bots on speed.

## 2. Goals

- Detect stock changes for a configured list of products.
- Alert the owner within one check interval (default 2 minutes) of a restock,
  on the desktop and on their phone.
- Show every product's current status on one page, along with a history of what
  happened.
- Let the owner record when an item has been added to the cart or purchased,
  so the dashboard reflects what's already been grabbed.
- Be simple to run on a home computer: one Python process, no database server,
  no cloud account required.

## 3. Non-goals

- **No automatic checkout.** The tool never places orders.
- **No bypassing retailer protections.** No CAPTCHA solving, queue skipping,
  proxy rotation, fingerprint spoofing or bot-detection evasion.
- **No buying in bulk.** It's for one person's purchases within retailer limits.
- **No direct Muse integration.** Muse has no public API; the hand-off is a link.
- **No multi-user hosting.** The dashboard is for one person on their own machine
  or home network.

## 4. Users and workflow

1. The owner lists products in `config.toml` and starts `python app.py`.
2. The background watcher checks each product on its interval.
3. When a product goes from not-in-stock to in-stock:
   - the dashboard shows a banner, plays a sound, shows a browser pop-up and
     flashes the tab title;
   - a push notification is sent via ntfy and/or Discord, if configured, with a
     link to the product page.
4. The owner opens the link and checks out, or sends the link to Muse to buy.
5. The owner clicks **Added to cart**, then **Purchased** on the dashboard.
   The watcher stops changing that product's status until **Watch again** is
   clicked.

## 5. Architecture

```
config.toml ──> app.py ──┬── watcher thread ──> checkers.py ──> retailer API / page
                         │          │
                         │          └──> notify.py ──> ntfy / Discord
                         │
                         ├── SQLite (watcher.db): products, events
                         │
                         └── Flask HTTP server ──> static/index.html (dashboard)
```

| File | Responsibility |
|---|---|
| `app.py` | Loads config, owns the SQLite database, runs the watcher loop and the Flask API |
| `checkers.py` | One function per retailer type; returns in-stock, price, name, or raises `CheckError` |
| `notify.py` | Sends ntfy and Discord notifications; failures are logged, never fatal |
| `static/index.html` | Dashboard: polls the API every 4 seconds, renders cards and the activity log, raises browser alerts |
| `config.example.toml` | Documented template; copied to `config.toml` (git-ignored) |

Dependencies: Python 3.11+ (for `tomllib`), Flask, requests.

## 6. Product statuses

| Status | Set by | Meaning |
|---|---|---|
| `unknown` | system | Not checked yet, or just reset |
| `out_of_stock` | watcher | Last check found it unavailable |
| `in_stock` | watcher | Last check found it available |
| `error` | watcher | The check failed; the message is shown on the card |
| `in_cart` | owner | Owner clicked **Added to cart** |
| `purchased` | owner | Owner clicked **Purchased** |

Rules:
- The watcher never overwrites `in_cart` or `purchased`; only **Watch again**
  (reset) returns a product to `unknown`.
- An alert fires only on a *transition* into `in_stock`, not on every check
  while it stays in stock.
- A product failing repeatedly logs one `error` event, not one per check.

## 7. Retailer checkers

| Type | Method | Required fields | Reliability |
|---|---|---|---|
| `bestbuy` | Best Buy Products API (`onlineAvailability`, `salePrice`, `name`) | `sku`, `bestbuy_api_key` | High: official API |
| `page` | Download the product page, then decide (see below) | `url`; optional `method`, `out_of_stock_text`, `in_stock_text`, `store` | Medium to low: big retailers may block or render with JavaScript |
| `mock` | Random (35% in stock) | — | Testing only |

### 7.1 How `page` decides

1. **Product data (`method = "auto"` or `"data"`):** read
   `<script type="application/ld+json">` blocks and find a schema.org `Product`
   with `offers.availability` (also inside `@graph` and `AggregateOffer`).
   - In stock: `InStock`, `LimitedAvailability`, `OnlineOnly`, `PreOrder`, `PreSale`
   - Out of stock: `OutOfStock`, `SoldOut`, `Discontinued`, `InStoreOnly`, `BackOrder`
   - Price and name are taken from the same data when present.
2. **Block page:** if the page contains a known bot-check marker (Walmart
   "Robot or human?", Amazon CAPTCHA text, PerimeterX, Akamai "Access Denied",
   Imperva, Cloudflare challenge), report **Blocked**. Never report it as out of stock.
3. **Text (`method = "auto"` or `"text"`):** out-of-stock phrases are checked
   before in-stock phrases. Phrases come from the product, else the store preset,
   else defaults.
4. Otherwise: error "Couldn't tell if it's in stock".

### 7.2 Store presets

Matched by the URL's domain (including subdomains), giving a display name and
fallback phrases: Best Buy, Target, Amazon, Walmart, Microsoft Store, Xbox,
ASUS Store, Newegg, PlayStation Direct, My Nintendo Store, GameStop, B&H Photo,
Costco, Sam's Club, Micro Center, Dell, Antonline. Unknown domains show the
domain name and use default phrases. The phrases are best guesses and haven't
been tested against live pages.

### 7.3 Protected stores

Amazon, Walmart, Target and PlayStation Direct are expected to block plain
page checks some or all of the time. The tool reports **Blocked** and does not
use proxies, headless browsers, CAPTCHA solvers or fingerprint spoofing to get
around it. Possible future sources are official programs the owner qualifies
for (e.g. Walmart's affiliate API, Amazon's affiliate product API) or paid price
trackers' APIs.

### 7.4 Errors

Errors are turned into plain messages, e.g. HTTP 403/429/503 → "Blocked … this
store is refusing automated checks".

## 8. Check timing

- Default interval: `settings.check_interval_seconds` (120 s).
- Per-product override: `check_interval_seconds`.
- Minimum: 60 s for real retailers, 5 s for `mock`.
- ±10% random jitter on each interval; staggered start (0–3 s).
- **Check now** on the dashboard runs one check immediately.

## 9. HTTP API

All endpoints are served by Flask on `settings.host:settings.port`
(default `127.0.0.1:5000`).

| Method & path | Body | Result |
|---|---|---|
| `GET /` | — | Dashboard page |
| `GET /api/state` | — | `{products: [...], events: [last 50], server_time}` |
| `POST /api/products/<id>/status` | `{"status": "in_cart" \| "purchased" \| "reset"}` | Sets status, records an event; `in_cart` can send a phone alert |
| `POST /api/products/<id>/check` | — | Starts an immediate check in the background |

Unknown product → 404. Invalid status → 400.

## 10. Data

SQLite file `watcher.db` (git-ignored), created on start.

- `products(id, name, retailer, url, status, price, error, last_checked, last_change)`
  — synced from config on every start; products removed from config are deleted.
- `events(id, ts, product_id, kind, message)` — kinds: `in_stock`,
  `out_of_stock`, `in_cart`, `purchased`, `reset`, `error`.

## 11. Notifications

| Channel | Config | Triggered by |
|---|---|---|
| Dashboard banner, sound, browser pop-up, tab flash | Owner clicks **Enable alerts** once | New `in_stock` or `in_cart` events |
| ntfy push | `notifications.ntfy_topic` (and optional `ntfy_server`) | `in_stock`; `in_cart` if `notify_on_cart` |
| Discord | `notifications.discord_webhook` | Same as ntfy |

## 12. Security and privacy

- Binds to `127.0.0.1` by default. `0.0.0.0` (phone on the same Wi-Fi) is opt-in
  and documented as trusted-network only; the API has no authentication.
- `config.toml` (API key, webhook, ntfy topic) and `watcher.db` are git-ignored.
- The ntfy topic acts as a password; the docs say to make it hard to guess.
- Dashboard output is HTML-escaped; product links are limited to http(s).
- Payment details are never handled by this tool.

## 13. Compliance

- Only Best Buy's official API and plain page requests at human-like rates.
- Respects the retailer's purchase process; checkout is always done by a person
  or by an agent the person approves.
- Retailer terms of service still apply to the owner's account.
