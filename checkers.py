"""Stock checkers: one function per retailer type.

Each checker takes a product dict (from config.toml) plus the settings dict
and returns a Result, or raises CheckError with a human-readable message.
"""
import os
import random
from dataclasses import dataclass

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
    pass


def check(product: dict, settings: dict) -> Result:
    retailer = product.get("retailer", "page")
    fn = CHECKERS.get(retailer)
    if fn is None:
        raise CheckError(f"Unknown retailer type '{retailer}'")
    try:
        return fn(product, settings)
    except requests.HTTPError as e:
        code = e.response.status_code if e.response is not None else "?"
        if code in (403, 429):
            raise CheckError(
                f"HTTP {code}: the site is blocking automated checks. "
                "Slow down the interval, or use an API-based retailer type."
            ) from e
        raise CheckError(f"HTTP {code} from {retailer}") from e
    except requests.RequestException as e:
        raise CheckError(f"Network error: {e.__class__.__name__}") from e


def check_bestbuy(product: dict, settings: dict) -> Result:
    """Best Buy's official Products API (free key: developer.bestbuy.com)."""
    key = settings.get("bestbuy_api_key") or os.environ.get("BESTBUY_API_KEY")
    if not key:
        raise CheckError("Add your Best Buy API key to config.toml (bestbuy_api_key)")
    sku = str(product.get("sku", "")).strip()
    if not sku.isdigit():
        raise CheckError("Set a numeric Best Buy 'sku' for this product")
    r = requests.get(
        f"https://api.bestbuy.com/v1/products/{sku}.json",
        params={"apiKey": key, "show": "sku,name,salePrice,onlineAvailability,url"},
        timeout=15,
    )
    if r.status_code == 404:
        raise CheckError(f"Best Buy has no product with SKU {sku}")
    r.raise_for_status()
    data = r.json()
    return Result(
        in_stock=bool(data.get("onlineAvailability")),
        price=data.get("salePrice"),
        name=data.get("name"),
    )


def check_page(product: dict, settings: dict) -> Result:
    """Generic check: download the product page and look for text.

    Out-of-stock phrases are checked first, because many pages show an
    'Add to cart' button somewhere even when the item is sold out.
    Works on simple store pages; big retailers that build the page with
    JavaScript or use bot protection may not work with this method.
    """
    r = requests.get(
        product["url"],
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"},
        timeout=20,
    )
    r.raise_for_status()
    text = r.text.lower()
    out_phrases = product.get("out_of_stock_text", ["out of stock", "sold out", "unavailable"])
    in_phrases = product.get("in_stock_text", ["add to cart"])
    if any(p.lower() in text for p in out_phrases):
        return Result(in_stock=False)
    if any(p.lower() in text for p in in_phrases):
        return Result(in_stock=True)
    raise CheckError("Couldn't find in-stock or out-of-stock text on the page; adjust the phrases")


def check_mock(product: dict, settings: dict) -> Result:
    """Fake product for testing the dashboard and notifications."""
    return Result(in_stock=random.random() < 0.35, price=499.99)


CHECKERS = {
    "bestbuy": check_bestbuy,
    "page": check_page,
    "mock": check_mock,
}
