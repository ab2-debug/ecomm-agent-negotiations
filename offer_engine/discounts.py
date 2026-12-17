"""Single-use discount codes. Simulated unless LIVE=1.

Live codes are created through the Shopify Admin API and need SHOPIFY_SHOP,
SHOPIFY_CLIENT_ID and SHOPIFY_CLIENT_SECRET with the write_discounts scope.
"""

import os
from datetime import datetime, timedelta, timezone

import requests

CODE_LIFETIME = timedelta(hours=24)

MUTATION = """
mutation CreateNegotiatedDiscount($basicCodeDiscount: DiscountCodeBasicInput!) {
  discountCodeBasicCreate(basicCodeDiscount: $basicCodeDiscount) {
    codeDiscountNode { id }
    userErrors { field message }
  }
}
"""


def _iso(moment):
    return moment.isoformat(timespec="seconds").replace("+00:00", "Z")


def create_discount(policy, amount, code):
    if os.getenv("LIVE") != "1":
        return {"discount_code": "SIMULATED-" + code, "discount_amount": amount}
    return create_shopify_discount(policy, amount, code)


def _shop_url():
    return f"https://{os.environ['SHOPIFY_SHOP']}.myshopify.com"


def get_access_token():
    response = requests.post(
        f"{_shop_url()}/admin/oauth/access_token",
        data={"grant_type": "client_credentials",
              "client_id": os.environ["SHOPIFY_CLIENT_ID"],
              "client_secret": os.environ["SHOPIFY_CLIENT_SECRET"]},
        timeout=30)
    response.raise_for_status()
    data = response.json()
    scopes = {s.strip() for s in data.get("scope", "").split(",")}
    if "write_discounts" not in scopes:
        raise RuntimeError(
            "Shopify token does not have write_discounts permission. "
            "Check app scopes and reinstall/update the app if needed.")
    return data["access_token"]


def create_shopify_discount(policy, amount, code):
    now = datetime.now(timezone.utc)
    ends_at = _iso(now + CODE_LIFETIME)
    variables = {"basicCodeDiscount": {
        "title": f"Negotiated deal: {policy.title}",
        "code": code,
        "startsAt": _iso(now),
        "endsAt": ends_at,
        "context": {"all": "ALL"},
        "customerGets": {
            "items": {"products": {"productsToAdd": [policy.product_id]}},
            "value": {"discountAmount": {"amount": f"{amount:.2f}",
                                         "appliesOnEachItem": False}},
        },
        "usageLimit": 1,
        "appliesOncePerCustomer": True,
    }}
    api_version = os.getenv("SHOPIFY_API_VERSION", "2026-10")
    response = requests.post(
        f"{_shop_url()}/admin/api/{api_version}/graphql.json",
        headers={"Content-Type": "application/json",
                 "X-Shopify-Access-Token": get_access_token()},
        json={"query": MUTATION, "variables": variables},
        timeout=30)
    response.raise_for_status()
    result = response.json()
    if result.get("errors"):
        raise RuntimeError(f"Shopify GraphQL errors: {result['errors']}")
    payload = result["data"]["discountCodeBasicCreate"]
    if payload["userErrors"]:
        raise RuntimeError(f"Shopify discount errors: {payload['userErrors']}")
    if not payload["codeDiscountNode"]:
        raise RuntimeError("Shopify did not return a discount.")
    return {"discount_code": code, "discount_id": payload["codeDiscountNode"]["id"],
            "discount_amount": amount, "expires_at": ends_at}
