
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

CART_ID = (
    "gid://shopify/Cart/"
    "hWNJsRlyxVoRzwjWotyOcE9I"
    "?key=dcc26396703e0d9f947266f4627cb8f7"
)

DISCOUNT_CODE = "DAYBED-3F6544CB"

payload = {
    "jsonrpc": "2.0",
    "method": "tools/call",
    "id": 1,
    "params": {
        "name": "create_checkout",
        "arguments": {
            "checkout": {
                "cart_id": CART_ID,
                "line_items": [],
                "discounts": {
                    "codes": [DISCOUNT_CODE]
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

print("Creating Shopify checkout with negotiated discount...")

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

content = result.get("result", {}).get(
    "structuredContent",
    result.get("result", {})
)

print("\nSHOPIFY CHECKOUT RESPONSE:")
print(json.dumps(content, indent=2))

if result.get("result", {}).get("isError"):
    raise RuntimeError("Shopify reported a checkout error.")
