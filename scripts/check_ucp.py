
import os
import requests
from dotenv import load_dotenv
from pathlib import Path

load_dotenv(Path(__file__).parent.parent / ".env")

SHOP = os.environ["SHOPIFY_SHOP"]
STORE_URL = f"https://{SHOP}.myshopify.com"

print("Checking Shopify UCP discovery...")
print("Store:", STORE_URL)

response = requests.get(
    f"{STORE_URL}/.well-known/ucp",
    timeout=30
)

print("\nHTTP Status:", response.status_code)
response.raise_for_status()

profile = response.json()

print("\nUCP VERSION:")
print(profile.get("ucp", {}).get("version"))

print("\nAVAILABLE SERVICES:")
services = profile.get("ucp", {}).get("services", {})

for service_name, service_list in services.items():
    for service in service_list:
        print("Service:", service_name)
        print("Transport:", service.get("transport"))
        print("Endpoint:", service.get("endpoint"))

print("\nAVAILABLE CAPABILITIES:")
capabilities = profile.get("ucp", {}).get("capabilities", {})

for capability in capabilities:
    print("-", capability)
