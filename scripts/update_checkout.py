
import os
import json
import requests
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

SHOP = os.environ["SHOPIFY_SHOP"]
ENDPOINT = f"https://{SHOP}.myshopify.com/api/ucp/mcp"

AGENT_PROFILE = (
    "https://shopify.dev/ucp/agent-profiles/examples/"
    "2026-08-25/valid-with-capabilities.json"
)

CHECKOUT_ID = (
    "gid://shopify/Checkout/"
    "hWNJsRlyxVoRzwjWotyOcE9I"
    "?key=dcc26396703e0d9f947266f4627cb8f7"
)

VARIANT_ID = "gid://shopify/ProductVariant/69225981280625"

LINE_ITEM_ID = (
    "gid://shopify/CartLine/"
    "65cb010d-a33e-4858-99ab-585ef7df2ba7"
    "?cart=hWNJsRlyxVoRzwjWotyOcE9I"
)

payload = {
    "jsonrpc": "2.0",
    "method": "tools/call",
    "id": 1,
    "params": {
        "name": "update_checkout",
        "arguments": {
            "id": CHECKOUT_ID,
            "checkout": {
                "currency": "USD",
                "line_items": [
                    {
                        "quantity": 1,
                        "item": {
                            "id": VARIANT_ID
                        }
                    }
                ],
                "buyer": {
                    "email": "demo-buyer@example.com"
                },
                "context": {
                    "address_country": "US"
                },
                "discounts": {
                    "codes": ["DAYBED-3F6544CB"]
                },
                "fulfillment": {
                    "methods": [
                        {
                            "type": "shipping",
                            "line_item_ids": [LINE_ITEM_ID],
                            "destinations": [
                                {
                                    "first_name": "Demo",
                                    "last_name": "Buyer",
                                    "street_address": "1 Market St",
                                    "address_locality": "San Francisco",
                                    "address_region": "CA",
                                    "postal_code": "94105",
                                    "address_country": "US"
                                }
                            ]
                        }
                    ]
                }
            },
            "meta": {
                "ucp-agent": {
                    "profile": AGENT_PROFILE
                }
            }
        }
    }
}

print("Updating Shopify checkout with demo buyer and address...")

response = requests.post(
    ENDPOINT,
    json=payload,
    headers={"Content-Type": "application/json"},
    timeout=30
)

print("HTTP Status:", response.status_code)
response.raise_for_status()

result = response.json()

if "error" in result:
    raise RuntimeError(json.dumps(result["error"], indent=2))

checkout = result.get("result", {}).get(
    "structuredContent",
    result.get("result", {})
)

print("\nUPDATED CHECKOUT:")
print(json.dumps(checkout, indent=2))

if result.get("result", {}).get("isError"):
    raise RuntimeError("Shopify reported a checkout update error.")
