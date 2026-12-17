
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

VARIANT_ID = "gid://shopify/ProductVariant/69225981280625"


payload = {
    "jsonrpc": "2.0",
    "method": "tools/call",
    "id": 1,
    "params": {
        "name": "create_cart",
        "arguments": {
            "cart": {
                "line_items": [
                    {
                        "quantity": 1,
                        "item": {
                            "id": VARIANT_ID
                        }
                    }
                ],
                "context": {
                    "address_country": "US"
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

print("Buyer agent creating Shopify cart...")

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

print("\nSHOPIFY CART RESPONSE:")
print(json.dumps(content, indent=2))
