"""Tests for page parsing. Run with:  python -m unittest discover tests"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from checkers import CheckError, check_page_html, parse_jsonld, store_label  # noqa: E402


def page(jsonld: str = "", body: str = "") -> str:
    script = f'<script type="application/ld+json">{jsonld}</script>' if jsonld else ""
    return f"<html><head>{script}</head><body>{body}</body></html>"


IN_STOCK = """{"@context": "https://schema.org", "@type": "Product", "name": "Console X",
  "offers": {"@type": "Offer", "price": "499.99", "availability": "https://schema.org/InStock"}}"""
OUT_OF_STOCK = """{"@type": "Product", "name": "Console X",
  "offers": [{"@type": "Offer", "price": 499.99, "availability": "http://schema.org/OutOfStock"}]}"""
GRAPH = """{"@graph": [{"@type": "BreadcrumbList"}, {"@type": ["Product"], "name": "GPU",
  "offers": {"@type": "AggregateOffer", "lowPrice": "1,299.00",
             "offers": [{"availability": "SoldOut"}, {"availability": "InStock", "price": "1,299.00"}]}}]}"""


class JsonLdTests(unittest.TestCase):
    def test_in_stock_with_price_and_name(self):
        r = parse_jsonld(page(IN_STOCK))
        self.assertTrue(r.in_stock)
        self.assertEqual(r.price, 499.99)
        self.assertEqual(r.name, "Console X")

    def test_out_of_stock(self):
        self.assertFalse(parse_jsonld(page(OUT_OF_STOCK)).in_stock)

    def test_graph_and_aggregate_offer(self):
        r = parse_jsonld(page(GRAPH))
        self.assertTrue(r.in_stock)
        self.assertEqual(r.price, 1299.0)

    def test_no_data_returns_none(self):
        self.assertIsNone(parse_jsonld(page(body="hello")))
        self.assertIsNone(parse_jsonld(page("{not json")))

    def test_data_wins_over_text(self):
        # Page says "add to cart" somewhere, but the product data says out of stock
        r = check_page_html({"url": "https://www.newegg.com/p/1"}, page(OUT_OF_STOCK, "Add to cart"))
        self.assertFalse(r.in_stock)


class TextFallbackTests(unittest.TestCase):
    def test_out_of_stock_phrase_checked_first(self):
        html = page(body="Sold out. Customers also bought: Add to cart")
        self.assertFalse(check_page_html({"url": "https://shop.example.com/x"}, html).in_stock)

    def test_in_stock_phrase(self):
        html = page(body='<button>Add to Cart</button>')
        self.assertTrue(check_page_html({"url": "https://shop.example.com/x"}, html).in_stock)

    def test_store_preset_amazon(self):
        html = page(body='<input id="add-to-cart-button">')
        self.assertTrue(check_page_html({"url": "https://www.amazon.com/dp/B0TEST"}, html).in_stock)

    def test_custom_phrases(self):
        product = {"url": "https://x.com/p", "out_of_stock_text": ["coming soon"],
                   "in_stock_text": ["buy it"]}
        self.assertFalse(check_page_html(product, page(body="Coming soon")).in_stock)

    def test_block_page_is_error_not_out_of_stock(self):
        with self.assertRaises(CheckError) as ctx:
            check_page_html({"url": "https://www.walmart.com/ip/1"}, page(body="Robot or human?"))
        self.assertIn("Blocked", str(ctx.exception))

    def test_unknown_page_is_error(self):
        with self.assertRaises(CheckError):
            check_page_html({"url": "https://x.com/p"}, page(body="Welcome"))

    def test_method_data_without_data(self):
        with self.assertRaises(CheckError):
            check_page_html({"url": "https://x.com/p", "method": "data"}, page(body="Add to cart"))


class NeedsYouTests(unittest.TestCase):
    def kind_of(self, product, html):
        with self.assertRaises(CheckError) as ctx:
            check_page_html(product, html)
        return ctx.exception.kind

    def test_queue_page(self):
        html = page(body="You are now in line. Your estimated wait time is 12 minutes")
        self.assertEqual(self.kind_of({"url": "https://direct.playstation.com/x"}, html), "queue")

    def test_blocked_kind(self):
        self.assertEqual(self.kind_of({"url": "https://www.amazon.com/dp/X"},
                                      page(body="Enter the characters you see below")), "blocked")

    def test_unclear_page_is_setup(self):
        self.assertEqual(self.kind_of({"url": "https://x.com/p"}, page(body="Welcome")), "setup")


class StoreLabelTests(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(store_label({"retailer": "page", "url": "https://direct.playstation.com/en-us/x"}),
                         "PlayStation Direct")
        self.assertEqual(store_label({"retailer": "page", "url": "https://shop.asus.com/us/x"}), "ASUS Store")
        self.assertEqual(store_label({"retailer": "bestbuy"}), "Best Buy")
        self.assertEqual(store_label({"retailer": "page", "url": "https://www.someshop.com/x"}), "someshop.com")
        self.assertEqual(store_label({"retailer": "page", "url": "https://a.com", "store": "Mine"}), "Mine")


if __name__ == "__main__":
    unittest.main()
