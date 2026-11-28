# Stock Bounty Hunter — Plan & State

_Last updated: 2026-11-28_

Living document: what's done, what's next, and the decisions behind it.
The product itself is described in [spec.md](spec.md).

Legend: ✅ done · 🟡 in progress · ⬜ to do · 🧪 tested · ⚠️ not yet tested

## Current state

**Phase 1 (MVP) is built and pushed to `main`.** It has not yet been run on the
owner's computer or against a real retailer.

| Area | State | Notes |
|---|---|---|
| Watcher loop, SQLite storage | ✅ 🧪 | Tested with the mock product |
| Dashboard (cards, activity log, buttons) | ✅ 🧪 | Tested in a browser at desktop and phone widths |
| In-stock banner and sound on the dashboard | ✅ 🧪 | Fired on the mock product going in stock |
| Browser pop-up notifications | ✅ ⚠️ | Needs a real browser with permission granted |
| Best Buy API checker | ✅ ⚠️ | Needs an API key and real SKUs |
| Generic page checker (product data + text) | ✅ 🧪 | 13 unit tests on sample pages; not yet tried on live stores |
| Store presets (17 stores) | ✅ ⚠️ | Phrases are best guesses; need checking against real product pages |
| Bot-check page detection | ✅ 🧪 | Reports "Blocked" instead of "out of stock" |
| "Needs you" alerts (queue, blocked, setup, failing, cart reminder) | ✅ 🧪 | Tested end to end with simulated problems and a local stand-in for ntfy; each alert sent once, not repeated |
| ntfy / Discord alerts | ✅ ⚠️ | Needs a topic or webhook |
| Local install with a virtual environment | ⬜ | See Phase 2 |

## Phases

### Phase 1 — MVP ✅
- ✅ Config file with products, intervals, notifications
- ✅ Checkers: `bestbuy` (official API), `page` (text match), `mock`
- ✅ Background watcher with minimum 60 s interval and jitter
- ✅ Statuses: unknown, out of stock, in stock, error, in cart, purchased
- ✅ Dashboard with alerts and Added to cart / Purchased / Watch again / Check now
- ✅ ntfy and Discord notifications
- ✅ README, `.gitignore`, `requirements.txt`
- ✅ Pushed to `Vash2081/stock-bounty-hunter` `main`

### Phase 2 — Set up and go live ⬜
- ⬜ Clone into the master Python folder, create `venv`, install requirements
- ⬜ Copy `config.example.toml` to `config.toml`
- ⬜ Run with the demo item; confirm the browser pop-up and sound work
- ⬜ Get a Best Buy API key (developer.bestbuy.com)
- ⬜ Decide the product list (which consoles or electronics, which stores)
- ⬜ Add real SKUs and URLs; confirm each card shows a real status, not an error
- ⬜ Set up ntfy on the phone (or a Discord webhook) and confirm an alert arrives
- ⬜ Remove the demo item
- ⬜ Decide where it runs 24/7 (desktop left on, Raspberry Pi or a small server)

### Phase 3 — More stores 🟡
- ✅ Page checker reads schema.org product data first, text second
- ✅ Store presets: Best Buy, Target, Amazon, Walmart, Microsoft Store, Xbox,
  ASUS Store, Newegg, PlayStation Direct, My Nintendo Store, GameStop, B&H,
  Costco, Sam's Club, Micro Center, Dell, Antonline
- ✅ Detects bot-check pages and reports "Blocked"
- ✅ Config template has an example for each requested store
- ✅ Unit tests (`python -m unittest discover tests`)
- ⬜ Try one real product per store from the owner's home connection and fill in
  the results table below
- ⬜ Fix phrases for any store that shows "Couldn't tell"
- ⬜ For stores that block: turn on that store's own "notify me" alerts; look
  into official options the owner qualifies for (Walmart affiliate API,
  Amazon affiliate product API, paid price-tracker APIs). No bot-detection evasion.

#### Store results (fill in after live testing)

| Store | Method | Result |
|---|---|---|
| Best Buy | Official API | ⬜ not tested |
| Target | Page | ⬜ not tested (strong bot protection expected) |
| Amazon | Page | ⬜ not tested (strong bot protection expected) |
| Walmart | Page | ⬜ not tested (strong bot protection expected) |
| Microsoft Store / Xbox | Page | ⬜ not tested |
| ASUS Store | Page | ⬜ not tested |
| Newegg | Page | ⬜ not tested |
| PlayStation Direct | Page | ⬜ not tested (queue + bot protection expected) |
| GameStop, B&H, Costco, Sam's Club, Micro Center, Dell, Antonline, Nintendo | Page | ⬜ not tested |

### Phase 3b — "Needs you" alerts ✅
- ✅ Every check failure has a kind: queue, blocked, setup, network, error
- ✅ Waiting-room queue detection with an urgent alert
- ✅ Alerts for blocked stores, setup problems and errors; connection problems
  only after 5 failures in a row; reminders every 6 hours while unresolved
- ✅ Cart reminder after 15 minutes "In cart"
- ✅ Priorities: urgent (in stock, queue), high, default; Discord `@here` option
- ✅ Dashboard: amber "Needs you" cards, "N need you" count, pop-ups that stay
  until dismissed
- ✅ No duplicate "in stock" alert after a blocked check in between
- ⬜ Confirm on the owner's phone that urgent ntfy alerts break through

### Phase 4 — Nice to have ⬜
- ⬜ Add and edit products from the dashboard instead of `config.toml`
- ⬜ Price limit per product (alert only at or below a target price)
- ⬜ Quiet hours for phone alerts
- ⬜ Run on startup (Windows Task Scheduler / macOS launchd / systemd)
- ⬜ Optional opt-in add-to-cart in the owner's own logged-in browser
  (Playwright); stops at the cart and never checks out
- ⬜ Basic tests for status transitions and the API

## Decisions

| Decision | Reason |
|---|---|
| Alerts plus human (or Muse) checkout, no auto-checkout | Safest for the owner's retailer accounts; avoids the scalper-bot arms race; Muse already asks for approval before buying |
| No CAPTCHA or bot-detection bypass | Out of scope by design; also the fastest way to get an account banned |
| Minimum 60 s between checks | Polite to retailers and less likely to be blocked |
| Best Buy API first | Official and reliable, so no scraping |
| Manual Added to cart / Purchased buttons | Muse has no public API, so the dashboard can't see its cart |
| Flask + SQLite + a single HTML file | Runs anywhere with Python, no build step or database server |
| Bind to localhost by default | The API has no login |
| Own repo (`stock-bounty-hunter`) | Unrelated to the `af-crm-books` project |

## Open questions

- ~~Which stores?~~ Best Buy, Target, Amazon, Walmart, Microsoft Store, ASUS,
  Newegg, PlayStation Direct, plus other popular stores.
- Which specific products (consoles, GPUs, handhelds)?
- Phone alerts: ntfy or Discord?
- Will it run on a desktop, a Raspberry Pi or a server?
- Windows or Mac? (Affects the virtual environment commands and running on startup.)

## Log

- **2026-11-28** — Discussed approaches (alert-only, add-to-cart, auto-checkout)
  and Meta's Muse agent. Built the MVP, tested it with a mock product, and pushed
  it to `main`. Added `spec.md` and this file. Local setup is waiting on the owner's
  computer.
- **2026-11-28** — Added the stores the owner picked plus other popular ones:
  product-data parsing, store presets, block-page detection, config examples
  and unit tests. Live store testing is still to do.
- **2026-11-28** — Owner asked to be notified whenever something needs them.
  Added "needs you" alerts (queue, blocked, setup, failing, cart reminder) with
  priorities and reminders; 16 unit tests plus an end-to-end test of the alerts.
