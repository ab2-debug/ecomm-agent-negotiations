
import os
import requests
from pathlib import Path
from dotenv import load_dotenv

load_dotenv(Path(__file__).parent.parent / ".env")

SHOP = os.environ["SHOPIFY_SHOP"]
CLIENT_ID = os.environ["SHOPIFY_CLIENT_ID"]
CLIENT_SECRET = os.environ["SHOPIFY_CLIENT_SECRET"]
API_VERSION = os.getenv("SHOPIFY_API_VERSION", "2026-10")

BASE_URL = f"https://{SHOP}.myshopify.com"


def get_access_token():
    """Exchange app credentials for a Shopify access token."""

    response = requests.post(
        f"{BASE_URL}/admin/oauth/access_token",
        data={
            "grant_type": "client_credentials",
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET
        },
        timeout=20
    )

    response.raise_for_status()
    data = response.json()

    print("Authentication successful!")
    print("Granted scopes:", data.get("scope"))
    print("Token expires in:", data.get("expires_in"), "seconds")

    return data["access_token"]


def find_daybed(token):
    """Find the daybed and retrieve its product and variant IDs."""

    url = f"{BASE_URL}/admin/api/{API_VERSION}/graphql.json"

    query = """
    query {
      products(first: 20) {
        edges {
          node {
            id
            title
            status
            totalInventory
            variants(first: 10) {
              edges {
                node {
                  id
                  title
                  sku
                  price
                  inventoryQuantity
                }
              }
            }
          }
        }
      }
    }
    """

    response = requests.post(
        url,
        json={"query": query},
        headers={
            "Content-Type": "application/json",
            "X-Shopify-Access-Token": token
        },
        timeout=20
    )

    response.raise_for_status()
    data = response.json()

    if data.get("errors"):
        raise RuntimeError(data["errors"])

    products = data["data"]["products"]["edges"]

    for edge in products:
        product = edge["node"]

        if product["title"].strip().lower() == \
                "nordic solid oak daybed".lower():

            print("\nDAYBED FOUND!")
            print("-----------------------------")
            print("Title:", product["title"])
            print("Status:", product["status"])
            print("Inventory:", product["totalInventory"])
            print("Product ID:", product["id"])

            for variant_edge in product["variants"]["edges"]:
                variant = variant_edge["node"]

                print("\nVariant:", variant["title"])
                print("SKU:", variant["sku"])
                print("Price:", variant["price"])
                print("Variant ID:", variant["id"])
                print("Variant inventory:", variant["inventoryQuantity"])

            return

    print("Daybed not found. Check the product title and publishing status.")


if __name__ == "__main__":
    token = get_access_token()
    find_daybed(token)

