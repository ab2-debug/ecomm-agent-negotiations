
import os
import json
import uuid
import secrets
import requests

from pathlib import Path
from datetime import datetime, timedelta, timezone
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP

load_dotenv(Path(__file__).with_name(".env"))

mcp = FastMCP("Seller Negotiation Agent")

# Private seller pricing rules (shared with the LLM version)
from seller_rules import RETAIL_PRICE, TARGET_PRICE, MINIMUM_PRICE

negotiation_sessions = {}

SHOP = os.environ["SHOPIFY_SHOP"]
CLIENT_ID = os.environ["SHOPIFY_CLIENT_ID"]
CLIENT_SECRET = os.environ["SHOPIFY_CLIENT_SECRET"]
PRODUCT_ID = os.environ["SHOPIFY_PRODUCT_ID"]
API_VERSION = os.getenv("SHOPIFY_API_VERSION", "2026-10")

BASE_URL = f"https://{SHOP}.myshopify.com"


def get_access_token():
    response = requests.post(
        f"{BASE_URL}/admin/oauth/access_token",
        data={
            "grant_type": "client_credentials",
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET
        },
        timeout=30
    )

    response.raise_for_status()
    data = response.json()

    scopes = {
        scope.strip()
        for scope in data.get("scope", "").split(",")
    }

    if "write_discounts" not in scopes:
        raise RuntimeError(
            "Shopify token does not have write_discounts permission. "
            "Check app scopes and reinstall/update the app if needed."
        )

    return data["access_token"]


def create_shopify_discount(discount_amount, code=None):
    token = get_access_token()

    # Generate a unique code for this negotiated deal
    code = code or "DAYBED-" + secrets.token_hex(4).upper()

    now = datetime.now(timezone.utc)
    starts_at = now.isoformat(timespec="seconds").replace("+00:00", "Z")
    ends_at = (
        now + timedelta(hours=24)
    ).isoformat(timespec="seconds").replace("+00:00", "Z")

    mutation = """
    mutation CreateNegotiatedDiscount(
      $basicCodeDiscount: DiscountCodeBasicInput!
    ) {
      discountCodeBasicCreate(
        basicCodeDiscount: $basicCodeDiscount
      ) {
        codeDiscountNode {
          id
          codeDiscount {
            ... on DiscountCodeBasic {
              title
              codes(first: 1) {
                nodes {
                  code
                }
              }
              startsAt
              endsAt
            }
          }
        }
        userErrors {
          field
          message
        }
      }
    }
    """

    variables = {
        "basicCodeDiscount": {
            "title": "Negotiated Nordic Oak Daybed Deal",
            "code": code,
            "startsAt": starts_at,
            "endsAt": ends_at,
            "context": {
                "all": "ALL"
            },
            "customerGets": {
                "items": {
                    "products": {
                        "productsToAdd": [PRODUCT_ID]
                    }
                },
                "value": {
                    "discountAmount": {
                        "amount": f"{discount_amount:.2f}",
                        "appliesOnEachItem": False
                    }
                }
            },
            "usageLimit": 1,
            "appliesOncePerCustomer": True
        }
    }

    response = requests.post(
        f"{BASE_URL}/admin/api/{API_VERSION}/graphql.json",
        headers={
            "Content-Type": "application/json",
            "X-Shopify-Access-Token": token
        },
        json={
            "query": mutation,
            "variables": variables
        },
        timeout=30
    )

    response.raise_for_status()
    result = response.json()

    if result.get("errors"):
        raise RuntimeError(
            f"Shopify GraphQL errors: {result['errors']}"
        )

    payload = result["data"]["discountCodeBasicCreate"]

    if payload["userErrors"]:
        raise RuntimeError(
            f"Shopify discount errors: {payload['userErrors']}"
        )

    node = payload["codeDiscountNode"]

    if not node:
        raise RuntimeError("Shopify did not return a discount.")

    return {
        "discount_code": code,
        "discount_id": node["id"],
        "discount_amount": discount_amount,
        "expires_at": ends_at
    }


@mcp.tool()
def negotiate_with_seller(buyer_offer: int) -> str:
    """Evaluate a buyer's offer for the Nordic Solid Oak Daybed."""

    if buyer_offer <= 0 or buyer_offer > RETAIL_PRICE:
        return json.dumps({
            "decision": "reject",
            "message": "Please submit a valid offer."
        })

    session_id = str(uuid.uuid4())

    if buyer_offer >= TARGET_PRICE:
        expected_price = buyer_offer
        result = {
            "decision": "accept",
            "message": "We accept your offer.",
            "agreed_price": expected_price
        }
    elif buyer_offer >= MINIMUM_PRICE:
        expected_price = buyer_offer
        result = {
            "decision": "accept",
            "message": "We can accept your offer.",
            "agreed_price": expected_price
        }
    else:
        expected_price = TARGET_PRICE
        result = {
            "decision": "counter",
            "message": "Thank you for your offer. Our counteroffer is $890.",
            "counter_price": TARGET_PRICE
        }

    negotiation_sessions[session_id] = {
        "expected_price": expected_price,
        "status": "pending",
        "discount": None
    }

    result["session_id"] = session_id

    return json.dumps(result)


@mcp.tool()
def finalize_deal(session_id: str, accepted_price: int) -> str:
    """Validate buyer acceptance and create the Shopify discount."""

    session = negotiation_sessions.get(session_id)

    if not session:
        return json.dumps({
            "decision": "reject",
            "message": "Negotiation session not found."
        })

    # Repeated calls return the same result, not a new code
    if session["status"] == "finalized":
        return json.dumps({
            "decision": "finalized",
            **session["discount"]
        })

    if session["status"] != "pending":
        return json.dumps({
            "decision": "reject",
            "message": "This negotiation is not available."
        })

    if accepted_price != session["expected_price"]:
        return json.dumps({
            "decision": "reject",
            "message": "Accepted price does not match seller's offer."
        })

    if accepted_price < MINIMUM_PRICE:
        return json.dumps({
            "decision": "reject",
            "message": "Agreed price is below the seller's minimum."
        })

    discount_amount = RETAIL_PRICE - accepted_price

    try:
        if discount_amount > 0:
            discount = create_shopify_discount(discount_amount)
        else:
            discount = {
                "discount_code": None,
                "discount_amount": 0
            }

        session["status"] = "finalized"
        session["discount"] = {
            "agreed_price": accepted_price,
            **discount
        }

        return json.dumps({
            "decision": "finalized",
            "message": "Deal finalized successfully.",
            **session["discount"]
        })

    except Exception as error:
        return json.dumps({
            "decision": "error",
            "message": "Could not create the Shopify discount.",
            "details": str(error)
        })


if __name__ == "__main__":
    mcp.run(transport="stdio")
