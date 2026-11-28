# Stock Watcher

A small personal tool that watches products you want (consoles, GPUs, etc.),
shows their status on a dashboard, and alerts you the moment one comes in stock.
You (or an AI agent like Meta's Muse) then add it to your cart and check out.

It does **not** check out automatically and does not try to get around CAPTCHAs,
queues or bot protection. Checks are spaced at least 60 seconds apart.

## What you get

- **Dashboard** at http://localhost:5000: each product's status (out of stock,
  in stock, in cart, purchased), price, and when it was last checked, plus an
  activity log.
- **Alerts** when something comes in stock: a pop-up, a sound and a flashing tab
  title on the dashboard, plus optional phone push (ntfy) and Discord messages.
- **"Added to cart" / "Purchased" buttons** so you can track what Muse or you
  have already grabbed. Clicking "Added to cart" also sends a phone/Discord
  reminder to finish checkout.

## Setup

Needs Python 3.11 or newer.

```bash
cd stock-watcher
python -m venv venv
```

Activate it (macOS/Linux: `source venv/bin/activate`, Windows: `venv\Scripts\activate`), then:

```bash
pip install -r requirements.txt
```

```bash
cp config.example.toml config.toml
```

Edit `config.toml` (see the comments in it), then start it:

```bash
python app.py
```

Open http://localhost:5000 and click **Enable alerts** once so the browser can
show pop-ups and play sound.

The config comes with a fake "Demo item" that flips in and out of stock every
15 seconds so you can see alerts working. Delete it when you're done testing.

## Retailer types

| `retailer` | How it checks | Notes |
|---|---|---|
| `bestbuy` | Best Buy's official Products API | Most reliable. Free API key from developer.bestbuy.com. Needs the product `sku`. |
| `page` | Downloads the product page. Reads the page's built-in product data (schema.org) first, then looks for text like "sold out" / "add to cart" | Works with any store URL. Recognized stores get a name on the dashboard and tuned phrases. |
| `mock` | Random fake stock | For testing only. |

### Stores

Recognized automatically from the product URL: Best Buy, Target, Amazon,
Walmart, Microsoft Store, Xbox, ASUS Store, Newegg, PlayStation Direct,
My Nintendo Store, GameStop, B&H Photo, Costco, Sam's Club, Micro Center,
Dell and Antonline. Other stores work too, using default phrases.

**Amazon, Walmart, Target and PlayStation Direct** use strong bot protection
and may block checks. When that happens the card says **Blocked** (it won't
pretend the item is out of stock). This tool does not try to get around bot
protection. For those stores, also turn on the store's own "notify me" alerts.

None of the store-specific phrases have been tested against live pages yet. If a
card shows "Couldn't tell if it's in stock", add your own phrases to that product:

```toml
out_of_stock_text = ["sold out", "notify me"]
in_stock_text = ["add to cart"]
```

## Tests

```bash
python -m unittest discover tests
```

## "Needs you" alerts

Whenever something needs you to act, you get a phone/Discord notification and
the dashboard card turns amber (green for a queue):

| Situation | Alert | What to do |
|---|---|---|
| Item comes in stock | **Urgent** | Open the link and check out, or send it to Muse |
| A waiting-room queue appears (common during drops) | **Urgent** | Open the link and get in line yourself |
| Store is blocking the checks | High | Turn on the store's own restock alerts, or use a longer interval |
| Setup problem (missing API key, bad SKU or URL, page not understood) | Normal | Fix `config.toml` and restart |
| Checks keep failing (5 in a row) | Normal | Usually the store's site is down; check the link |
| Item sits "In cart" for 15 minutes | High | Finish checkout, then click **Purchased** |

Each problem alerts once, then reminds you every 6 hours while it lasts
(`attention_reminder_hours`). Short connection blips don't alert at all.
Purchase approvals Muse asks for come through Muse's own app or WhatsApp.

To try the alerts, set `mock_result` on the demo item to `"queue"`, `"blocked"`,
`"setup"` or `"network"`.

## Phone alerts

- **ntfy (easiest):** install the ntfy app (iOS/Android), subscribe to a topic
  name that's hard to guess, and put that name in `ntfy_topic`.
- **Discord:** create a webhook in a server you own and paste its URL into
  `discord_webhook`. Set `discord_mention_here = true` to get `@here` on urgent alerts.

On ntfy, urgent alerts use the highest priority, so they can sound even when
the phone is on Do Not Disturb if you allow that in the ntfy app.

To see the dashboard from your phone on the same Wi-Fi, set `host = "0.0.0.0"`
and open `http://<your-computer's-IP>:5000`. Anyone on your network could then
open it too, so only do this on a network you trust.

## Using it with Muse

When an alert arrives, tap the link and either check out yourself or send Muse
the link ("buy this at <link>"). Once it's in your cart, click **Added to cart**
on the dashboard; after checkout, click **Purchased**. The watcher stops
changing that item's status until you click **Watch again**.
