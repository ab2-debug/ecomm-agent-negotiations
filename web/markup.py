"""Machine-readable offer entry point for a product page's <head>.

Every visitor gets the same HTML, so this isn't cloaking: people just don't
look in the head. It carries the visible list price only (Google requires
structured data to match the price shown on the page) and never the target
or the floor.

There is no standard link relation for "make an offer", so the link uses
rel="alternate" with a clear title. Whether screen-scraping agents read
the head at all is what the agent test lab has to measure.
"""

import html
import json


def product_jsonld(policy, offer_url, currency="USD"):
    listing = policy.listing or {}
    description = (listing.get("description") or "").strip()
    description = f"{description} Offers considered.".strip()
    return {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": listing.get("title") or policy.title,
        "description": description,
        "offers": {
            "@type": "Offer",
            "price": f"{policy.list_price:.2f}",
            "priceCurrency": currency,
            "availability": "https://schema.org/InStock",
        },
        "potentialAction": {
            "@type": "Action",
            "name": "Make an offer",
            "target": {"@type": "EntryPoint", "urlTemplate": offer_url},
        },
    }


def head_tags(policy, offer_url, currency="USD"):
    """Return the <link> and JSON-LD <script> to add to the product page head."""
    data = json.dumps(product_jsonld(policy, offer_url, currency), indent=2)
    data = data.replace("</", "<\\/")  # a title can't close the script tag
    link = (f'<link rel="alternate" type="text/html" title="Make an offer" '
            f'href="{html.escape(offer_url, quote=True)}">')
    return f'{link}\n<script type="application/ld+json">\n{data}\n</script>'
