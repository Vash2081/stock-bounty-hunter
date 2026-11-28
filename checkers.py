"""Stock checkers: one function per retailer type.

Each checker takes a product dict (from config.toml) plus the settings dict
and returns a Result, or raises CheckError with a human-readable message.

Retailer types:
  bestbuy  Best Buy's official Products API (most reliable)
  page     Any store: reads the product page. Uses the page's built-in
           product data (schema.org JSON-LD) first, then falls back to
           looking for phrases like "sold out" / "add to cart".
  mock     Fake random stock, for testing.

This module only reads public pages at a polite rate. It does not solve
CAPTCHAs or try to get past bot protection: if a store shows a block page,
the check reports "blocked" instead.
"""
import html
import json
import os
import random
import re
from dataclasses import dataclass
from urllib.parse import urlparse

import requests

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


@dataclass
class Result:
    in_stock: bool
    price: float | None = None
    name: str | None = None


class CheckError(Exception):
    """A failed check. `kind` says what the owner needs to do about it:

    queue    a waiting-room queue is up (usually means a drop is happening)
    blocked  the store is refusing automated checks
    setup    something in config.toml needs fixing
    network  temporary connection problem; only worth an alert if it lasts
    error    anything else
    """

    def __init__(self, message: str, kind: str = "error"):
        super().__init__(message)
        self.kind = kind


# ---------------------------------------------------------------------------
# Store presets: display name + fallback phrases for the text check.
# Phrases are best guesses and may need adjusting per product page;
# override them per product with out_of_stock_text / in_stock_text.
# ---------------------------------------------------------------------------
DEFAULT_OUT = ["out of stock", "sold out", "currently unavailable"]
DEFAULT_IN = ["add to cart"]

STORES = {
    "bestbuy.com": ("Best Buy", ["sold out", "coming soon"], ["add to cart"]),
    "target.com": ("Target", ["out of stock", "sold out", "isn't available"], ["add to cart", "ship it"]),
    "amazon.com": ("Amazon", ["currently unavailable", "temporarily out of stock"],
                   ['id="add-to-cart-button"', 'id="buy-now-button"']),
    "walmart.com": ("Walmart", ["out of stock", "get in-stock alert"], ["add to cart"]),
    "microsoft.com": ("Microsoft Store", ["out of stock", "sold out"], ["add to cart", "buy now"]),
    "asus.com": ("ASUS Store", ["sold out", "out of stock", "notify me"], ["add to cart", "buy now"]),
    "newegg.com": ("Newegg", ["out of stock", "sold out", "auto notify"], ["add to cart"]),
    "playstation.com": ("PlayStation Direct", ["out of stock", "sold out"], ["add to cart"]),
    "gamestop.com": ("GameStop", ["not available", "sold out", "out of stock"], ["add to cart"]),
    "bhphotovideo.com": ("B&H Photo", ["notify when available", "temporarily out of stock"], ["add to cart"]),
    "costco.com": ("Costco", ["out of stock", "sold out"], ["add to cart"]),
    "samsclub.com": ("Sam's Club", ["out of stock", "sold out"], ["add to cart"]),
    "microcenter.com": ("Micro Center", ["sold out", "out of stock"], ["add to cart", "in stock"]),
    "dell.com": ("Dell", ["out of stock", "sold out"], ["add to cart"]),
    "antonline.com": ("Antonline", ["out of stock", "sold out"], ["add to cart"]),
    "nintendo.com": ("My Nintendo Store", ["out of stock", "sold out"], ["add to cart"]),
    "xbox.com": ("Xbox", ["out of stock", "sold out"], ["add to cart", "buy now"]),
}

# Text that means a waiting-room queue is up (often right as a drop starts).
QUEUE_MARKERS = [
    "queue-it",
    "you are now in line",
    "you're in line",
    "you are in the queue",
    "your estimated wait time",
    "lots of people are trying to get in",
]

# Text that means "you got a bot-check page, not the product page".
BLOCK_MARKERS = [
    "robot or human",                           # Walmart
    "enter the characters you see below",       # Amazon
    "to discuss automated access to amazon",    # Amazon
    "px-captcha",                               # PerimeterX
    "pardon our interruption",                  # Distil / Imperva
    "access denied",                            # Akamai
    "request unsuccessful. incapsula",          # Imperva
    "checking your browser before accessing",   # Cloudflare
    "cf-challenge",                             # Cloudflare
]

IN_STOCK_AVAILABILITY = {"instock", "limitedavailability", "onlineonly", "preorder", "presale"}
OUT_OF_STOCK_AVAILABILITY = {"outofstock", "soldout", "discontinued", "instoreonly", "backorder"}


def _store_for(url: str):
    host = (urlparse(url or "").hostname or "").lower()
    for domain, preset in STORES.items():
        if host == domain or host.endswith("." + domain):
            return preset
    return None


def store_label(product: dict) -> str:
    """Name shown on the dashboard card."""
    if product.get("store"):
        return product["store"]
    retailer = product.get("retailer", "page")
    if retailer == "bestbuy":
        return "Best Buy"
    if retailer == "mock":
        return "Demo"
    preset = _store_for(product.get("url", ""))
    if preset:
        return preset[0]
    host = urlparse(product.get("url", "")).hostname or "store"
    return host.removeprefix("www.")


def check(product: dict, settings: dict) -> Result:
    retailer = product.get("retailer", "page")
    fn = CHECKERS.get(retailer)
    if fn is None:
        raise CheckError(f"Unknown retailer type '{retailer}'", "setup")
    try:
        return fn(product, settings)
    except requests.HTTPError as e:
        code = e.response.status_code if e.response is not None else "?"
        if code in (403, 429, 503):
            raise CheckError(
                f"Blocked (HTTP {code}): this store is refusing automated checks. "
                "Try a longer interval, or use the store's own restock alerts.",
                "blocked",
            ) from e
        if code == 404:
            raise CheckError("Page not found (404). Check the product URL.", "setup") from e
        raise CheckError(f"HTTP {code} from {store_label(product)}", "network") from e
    except requests.RequestException as e:
        raise CheckError(f"Network error: {e.__class__.__name__}", "network") from e


# ---------------------------------------------------------------------------
# Best Buy official API
# ---------------------------------------------------------------------------
def check_bestbuy(product: dict, settings: dict) -> Result:
    """Best Buy's official Products API (free key: developer.bestbuy.com)."""
    key = settings.get("bestbuy_api_key") or os.environ.get("BESTBUY_API_KEY")
    if not key:
        raise CheckError("Add your Best Buy API key to config.toml (bestbuy_api_key)", "setup")
    sku = str(product.get("sku", "")).strip()
    if not sku.isdigit():
        raise CheckError("Set a numeric Best Buy 'sku' for this product", "setup")
    r = requests.get(
        f"https://api.bestbuy.com/v1/products/{sku}.json",
        params={"apiKey": key, "show": "sku,name,salePrice,onlineAvailability,url"},
        timeout=15,
    )
    if r.status_code == 404:
        raise CheckError(f"Best Buy has no product with SKU {sku}", "setup")
    r.raise_for_status()
    data = r.json()
    return Result(
        in_stock=bool(data.get("onlineAvailability")),
        price=data.get("salePrice"),
        name=data.get("name"),
    )


# ---------------------------------------------------------------------------
# Generic product page
# ---------------------------------------------------------------------------
_JSONLD_RE = re.compile(
    r"<script[^>]*type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>",
    re.IGNORECASE | re.DOTALL,
)


def _walk(node):
    """Yield every dict inside a JSON-LD structure."""
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def _is_type(node: dict, name: str) -> bool:
    t = node.get("@type")
    types = t if isinstance(t, list) else [t]
    return any(isinstance(x, str) and x.lower() == name.lower() for x in types)


def _to_price(value):
    try:
        return float(str(value).replace(",", "").replace("$", ""))
    except (TypeError, ValueError):
        return None


def parse_jsonld(page_html: str) -> Result | None:
    """Read stock from schema.org Product/Offer data, if the page has it.

    Returns None when the page has no usable availability data.
    """
    for block in _JSONLD_RE.findall(page_html):
        try:
            data = json.loads(html.unescape(block.strip()))
        except (json.JSONDecodeError, ValueError):
            continue
        for node in _walk(data):
            if not _is_type(node, "Product"):
                continue
            offers = node.get("offers")
            offer_list = []
            for o in _walk(offers):
                if "availability" in o:
                    offer_list.append(o)
            if not offer_list:
                continue
            states = []
            price = None
            for o in offer_list:
                avail = str(o.get("availability", "")).rsplit("/", 1)[-1].lower()
                if avail in IN_STOCK_AVAILABILITY:
                    states.append(True)
                    price = price or _to_price(o.get("price") or o.get("lowPrice"))
                elif avail in OUT_OF_STOCK_AVAILABILITY:
                    states.append(False)
            if not states:
                continue
            if price is None and isinstance(offers, dict):
                price = _to_price(offers.get("price") or offers.get("lowPrice"))
            name = node.get("name") if isinstance(node.get("name"), str) else None
            return Result(in_stock=any(states), price=price, name=name)
    return None


def check_page_html(product: dict, page_html: str) -> Result:
    """Decide stock from a downloaded page. Split out so it can be tested."""
    method = product.get("method", "auto")   # auto | data | text
    if method in ("auto", "data"):
        result = parse_jsonld(page_html)
        if result is not None:
            return result
        if method == "data":
            raise CheckError("This page has no product availability data; try method = \"text\"", "setup")

    text = page_html.lower()
    if any(m in text for m in QUEUE_MARKERS):
        raise CheckError(
            "A waiting-room queue is up. That usually means a restock is happening: "
            "open the link to get in line.",
            "queue",
        )
    if any(m in text for m in BLOCK_MARKERS):
        raise CheckError(
            "Blocked: the store showed a bot-check page instead of the product. "
            "Try a longer interval, or use the store's own restock alerts.",
            "blocked",
        )
    preset = _store_for(product.get("url", ""))
    out_phrases = product.get("out_of_stock_text") or (preset[1] if preset else DEFAULT_OUT)
    in_phrases = product.get("in_stock_text") or (preset[2] if preset else DEFAULT_IN)
    if any(p.lower() in text for p in out_phrases):
        return Result(in_stock=False)
    if any(p.lower() in text for p in in_phrases):
        return Result(in_stock=True)
    raise CheckError(
        "Couldn't tell if it's in stock. The store may build the page with "
        "JavaScript; try adjusting out_of_stock_text / in_stock_text.",
        "setup",
    )


def check_page(product: dict, settings: dict) -> Result:
    if not product.get("url"):
        raise CheckError("Set a 'url' for this product", "setup")
    r = requests.get(
        product["url"],
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "en-US,en;q=0.9",
        },
        timeout=20,
    )
    # Queue-it style waiting rooms redirect to a queue host
    if "queue" in (urlparse(r.url).hostname or ""):
        raise CheckError(
            "A waiting-room queue is up. That usually means a restock is happening: "
            "open the link to get in line.",
            "queue",
        )
    r.raise_for_status()
    return check_page_html(product, r.text)


def check_mock(product: dict, settings: dict) -> Result:
    """Fake product for testing the dashboard and notifications.

    Set mock_result = "in_stock" / "out_of_stock" to fix the answer, or
    "queue" / "blocked" / "setup" / "network" / "error" to simulate a problem.
    """
    forced = product.get("mock_result")
    if forced in ("queue", "blocked", "setup", "network", "error"):
        raise CheckError(f"Simulated '{forced}' problem (mock product)", forced)
    if forced in ("in_stock", "out_of_stock"):
        return Result(in_stock=forced == "in_stock", price=499.99)
    return Result(in_stock=random.random() < 0.35, price=499.99)


CHECKERS = {
    "bestbuy": check_bestbuy,
    "page": check_page,
    "mock": check_mock,
}
