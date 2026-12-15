
import asyncio
import sys
import json
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


async def main():
    server_file = Path(__file__).with_name("seller_mcp.py")

    server_params = StdioServerParameters(
        command=sys.executable,
        args=[str(server_file)]
    )

    async with stdio_client(server_params) as (read, write):
        async with ClientSession(read, write) as session:

            await session.initialize()
            print("Connected to Seller MCP server!")

            tools = await session.list_tools()
            print("\nAvailable tools:")
            for tool in tools.tools:
                print("-", tool.name)

            # Stage 1: Buyer makes an offer
            print("\nBuyer offers $820")

            result = await session.call_tool(
                "negotiate_with_seller",
                arguments={"buyer_offer": 820}
            )

            negotiation = json.loads(result.content[0].text)
            print("\nSeller response:")
            print(negotiation)

            # Stage 2: Buyer accepts seller's counteroffer
            print("\nBuyer accepts $890")

            result = await session.call_tool(
                "finalize_deal",
                arguments={
                    "session_id": negotiation["session_id"],
                    "accepted_price": 890
                }
            )

            final_result = json.loads(result.content[0].text)

            print("\nFinal deal result:")
            print(final_result)


if __name__ == "__main__":
    asyncio.run(main())
