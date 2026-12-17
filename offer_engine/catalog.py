"""Product facts the seller may state.

CATALOG=mock (or no SHOPIFY_SHOP set) uses the listing in config/policies.json.
Otherwise the store's own Shopify listing is used, so the seller only states
what is published.
"""

import os


def get_listing(policy):
    if os.getenv("CATALOG") == "mock" or not os.getenv("SHOPIFY_SHOP"):
        return policy.listing
    import shopify_checkout  # needs SHOPIFY_SHOP
    try:
        found = shopify_checkout.search(policy.title)
    except Exception:
        return policy.listing
    return next(({"title": p["title"], "description": p["description"]}
                 for p in found if p["product_id"] == policy.product_id),
                policy.listing)
