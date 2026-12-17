
import os
import json
import requests
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

SHOP = os.environ["SHOPIFY_SHOP"]

ENDPOINT = f"https://{SHOP}.myshopify.com/api/ucp/mcp"

# Shopify's official example profile for initial testing
AGENT_PROFILE = (
    "https://shopify.dev/ucp/agent-profiles/examples/"
    "2026-08-25/valid-with-capabilities.json"
)


def call_ucp_tool(tool_name, arguments):
    payload = {
        "jsonrpc": "2.0",
        "method": "tools/call",
        "id": 1,
        "params": {
            "name": tool_name,
            "arguments": {
                **arguments,
                "meta": {
                    "ucp-agent": {
                        "profile": AGENT_PROFILE
                    }
                }
            }
        }
    }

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

    return result.get("result", {})


print("Buyer agent searching Shopify catalog...")

result = call_ucp_tool(
    "search_catalog",
    {
        "catalog": {
            "query": "Nordic Solid Oak Daybed",
            "context": {
                "address_country": "US",
                "currency": "USD"
            }
        }
    }
)

print("\nSHOPIFY CATALOG RESPONSE:")
print(json.dumps(result.get("structuredContent", result), indent=2))

if result.get("isError"):
    raise RuntimeError("Shopify reported a catalog search error.")
