"""Budget signal tests. python -m unittest test_signals -v"""

import unittest

from web.signals import Signal, parse_budget, signals_from_url, update_session


class ParseBudgetTests(unittest.TestCase):
    def test_common_phrasings(self):
        cases = {
            "nordic oak daybed under 900": 900,
            "daybed below $900": 900,
            "oak daybed <$900": 900,
            "daybed <= 900": 900,
            "daybed less than 900 dollars": 900,
            "max 900 daybed": 900,
            "maximum: $900": 900,
            "daybed 900 max": 900,
            "daybed $900 or less": 900,
            "budget $900": 900,
            "budget of 1,200": 1200,
            "up to 1.5k": 1500,
            "no more than $899.99": 899,
            "Under 900": 900,
        }
        for text, budget in cases.items():
            with self.subTest(text=text):
                self.assertEqual(parse_budget(text), budget)

    def test_no_budget(self):
        for text in ("nordic oak daybed", "daybed 90cm wide", "sofa under 2 people",
                     "daybed 900mm", "", None, "2024 daybed"):
            with self.subTest(text=text):
                self.assertIsNone(parse_budget(text))


class UrlTests(unittest.TestCase):
    def test_shopify_price_filter(self):
        url = "https://shop.example/collections/daybeds?filter.v.price.lte=900"
        self.assertEqual(signals_from_url(url), [Signal(900, "filter")])

    def test_search_query(self):
        url = "https://shop.example/search?q=nordic+oak+daybed+under+900"
        self.assertEqual(signals_from_url(url), [Signal(900, "search")])

    def test_filter_ranks_above_search_and_sort(self):
        url = ("https://shop.example/search?q=daybed+under+950"
               "&filter.v.price.lte=900&sort_by=price-ascending")
        self.assertEqual([s.source for s in signals_from_url(url)],
                         ["filter", "search", "sort"])

    def test_sort_is_weak(self):
        signals = signals_from_url("https://shop.example/c?sort_by=price-ascending")
        self.assertEqual(signals, [Signal(None, "sort")])
        self.assertFalse(signals[0].strong)

    def test_junk_is_ignored(self):
        for url in ("https://shop.example/c?filter.v.price.lte=abc",
                    "https://shop.example/c?max_price=",
                    "https://shop.example/products/daybed"):
            with self.subTest(url=url):
                self.assertEqual(signals_from_url(url), [])


class SessionTests(unittest.TestCase):
    def test_signal_carries_to_later_pages(self):
        session = update_session(None, "https://s/c?filter.v.price.lte=900")
        session = update_session(session, "https://s/products/daybed")
        self.assertEqual(session, Signal(900, "filter"))

    def test_latest_strong_signal_wins(self):
        session = update_session(None, "https://s/c?filter.v.price.lte=900")
        session = update_session(session, "https://s/c?filter.v.price.lte=950")
        self.assertEqual(session.budget, 950)

    def test_weak_never_replaces_strong(self):
        session = update_session(None, "https://s/search?q=daybed+under+900")
        session = update_session(session, "https://s/c?sort_by=price-ascending")
        self.assertEqual(session, Signal(900, "search"))


if __name__ == "__main__":
    unittest.main()
