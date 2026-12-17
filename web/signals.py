"""Budget signals: what a visitor has told the store about their budget.

Only explicit, on-site behavior counts: a price filter, a budget in a site
search, a low-to-high price sort. Nothing about who the visitor is (location,
device, history, identity) is read, so the same rule applies to every visitor,
person or agent.

A signal only decides whether the offer form is shown. It never changes a price.
"""

import re
from dataclasses import dataclass
from urllib.parse import parse_qs, urlparse

# Query parameters that carry a maximum price. Shopify's storefront filters
# use filter.v.price.lte; the others are common on other platforms.
MAX_PRICE_PARAMS = ("filter.v.price.lte", "max_price", "price_max", "price[max]",
                    "maxprice")
SEARCH_PARAMS = ("q", "query", "search", "s")
SORT_PARAMS = ("sort_by", "sort", "order")
LOW_TO_HIGH = ("price-ascending", "price_asc", "price-asc", "price", "lowest-price")

_AMOUNT = r"\$?\s?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s?(k)?"
_BEFORE = (r"(?:under|below|less than|cheaper than|max(?:imum)?|up to|at most|"
           r"no more than|budget(?: of| is)?|<=?)")
_AFTER = r"(?:max(?:imum)?|or less|or under|budget|tops)"
BEFORE_RE = re.compile(rf"\b{_BEFORE}\s*:?\s*{_AMOUNT}\b|(?<!\w)<=?\s*{_AMOUNT}\b", re.I)
AFTER_RE = re.compile(rf"{_AMOUNT}\s+{_AFTER}\b", re.I)


@dataclass(frozen=True)
class Signal:
    budget: int | None  # whole dollars; None for a weak signal with no number
    source: str         # "filter", "search", or "sort"

    @property
    def strong(self):
        return self.budget is not None


def _to_int(number, thousands):
    value = float(number.replace(",", ""))
    if thousands:
        value *= 1000
    # Below $5 is almost always something else ("under 2 people").
    return int(value) if value >= 5 else None


def parse_budget(text):
    """Return the budget in whole dollars stated in free text, or None.

    >>> parse_budget("nordic oak daybed under 900")
    900
    """
    if not text:
        return None
    for regex in (BEFORE_RE, AFTER_RE):
        match = regex.search(text)
        if match:
            groups = [g for g in match.groups()]
            # BEFORE_RE has two alternatives, each with (number, k).
            pairs = [(groups[i], groups[i + 1]) for i in range(0, len(groups), 2)]
            for number, thousands in pairs:
                if number:
                    return _to_int(number, thousands)
    return None


def _first(query, names):
    for name in names:
        values = query.get(name) or query.get(name.lower())
        if values and values[0].strip():
            return values[0].strip()
    return None


def signals_from_url(url):
    """Every budget signal in one page URL, strongest first."""
    query = parse_qs(urlparse(url).query, keep_blank_values=False)
    found = []
    if (raw := _first(query, MAX_PRICE_PARAMS)) is not None:
        try:
            budget = _to_int(raw.replace("$", ""), None)
        except ValueError:
            budget = None
        if budget:
            found.append(Signal(budget, "filter"))
    if (budget := parse_budget(_first(query, SEARCH_PARAMS))) is not None:
        found.append(Signal(budget, "search"))
    if (_first(query, SORT_PARAMS) or "").lower() in LOW_TO_HIGH:
        found.append(Signal(None, "sort"))
    return found


def update_session(current, url):
    """Fold one page view into the session's signal.

    The latest strong signal wins (a visitor who raises their filter has raised
    their budget). A weak signal never replaces a strong one.
    """
    for signal in signals_from_url(url):
        if signal.strong:
            return signal
        if current is None:
            current = signal
    return current
