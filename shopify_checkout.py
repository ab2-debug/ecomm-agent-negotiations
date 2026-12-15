"""Buyer-side Shopify UCP calls: search, cart, checkout. No LLM involved."""

import json
import os

import requests

AGENT_PROFILE = (
    "https://shopify.dev/ucp/agent-profiles/examples/"
    "2026-08-25/valid-with-capabilities.json"
)

DEMO_EMAIL = "demo-buyer@example.com"
DEMO_ADDRESS = {
    "first_name": "Demo",
    "last_name": "Buyer",
    "street_address": "1 Market St",
    "address_locality": "San Francisco",
    "address_region": "CA",
    "postal_code": "94105",
    "address_country": "US",
}


def call(tool, arguments):
    response = requests.post(
        f"https://{os.environ['SHOPIFY_SHOP']}.myshopify.com/api/ucp/mcp",
        json={
            "jsonrpc": "2.0", "method": "tools/call", "id": 1,
            "params": {"name": tool, "arguments": {
                **arguments,
                "meta": {"ucp-agent": {"profile": AGENT_PROFILE}},
            }},
        },
        timeout=30,
    )
    response.raise_for_status()
    body = response.json()
    result = body.get("result", {})
    if "error" in body or result.get("isError"):
        raise RuntimeError(f"{tool} failed: {json.dumps(body, indent=2)}")
    return result.get("structuredContent", result)


def search(query):
    """Return available products, with prices in whole dollars."""
    found = call("search_catalog", {"catalog": {
        "query": query,
        "context": {"address_country": "US", "currency": "USD"},
    }})
    products = []
    for product in found.get("products", []):
        variant = next((v for v in product["variants"]
                        if v.get("availability", {}).get("available")), None)
        if variant:
            products.append({
                "product_id": product["id"],
                "variant_id": variant["id"],
                "title": product["title"],
                "description": product.get("description", {}).get("html", ""),
                "list_price": variant["price"]["amount"] / 100,
            })
    return products


def applied_discount(checkout):
    """Total discount in dollars that Shopify actually applied."""
    applied = checkout.get("discounts", {}).get("applied", [])
    return sum(d.get("amount", 0) for d in applied) / 100


def checkout_with_discount(variant_id, code, expected_discount):
    """Build a checkout and return its payment URL, or raise if the price is off."""
    codes = [code] if code else []
    context = {"address_country": "US"}
    items = [{"quantity": 1, "item": {"id": variant_id}}]

    cart = call("create_cart", {"cart": {"line_items": items, "context": context}})
    checkout = call("create_checkout", {"checkout": {
        "cart_id": cart["id"], "line_items": [], "discounts": {"codes": codes},
    }})
    checkout = call("update_checkout", {"id": checkout["id"], "checkout": {
        "currency": "USD",
        "line_items": items,
        "buyer": {"email": DEMO_EMAIL},
        "context": context,
        "discounts": {"codes": codes},
        "fulfillment": {"methods": [{
            "type": "shipping",
            "line_item_ids": [i["id"] for i in checkout["line_items"]],
            "destinations": [DEMO_ADDRESS],
        }]},
    }})

    actual = applied_discount(checkout)
    if actual != expected_discount:
        raise RuntimeError(
            f"Shopify applied ${actual:.2f} off, expected ${expected_discount:.2f}. "
            f"Not handing over the checkout. Messages: {checkout.get('messages')}"
        )
    return checkout["continue_url"]
