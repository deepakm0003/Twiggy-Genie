"""Use the official MCP SDK as an external Streamable HTTP client."""
import argparse, asyncio, httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
async def main(url):
    url=url.rstrip("/")
    async with httpx.AsyncClient(trust_env=False,timeout=40) as http:
        r=await http.post(url+"/api/eval/token",json={"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500});r.raise_for_status()
        token=r.json()["token"]
    async with httpx.AsyncClient(headers={"Authorization":"Bearer "+token},trust_env=False,timeout=40) as http:
        async with streamable_http_client(url+"/mcp",http_client=http) as (rd,wr,_):
            async with ClientSession(rd,wr) as session:
                await session.initialize()
                print("Available tools:",", ".join(x.name for x in (await session.list_tools()).tools))
                result=await session.call_tool("search_restaurants",{"max_price":300,"max_eta_minutes":30,"min_spice":4})
                data=result.structuredContent;assert not result.isError and data["dishes"]
                item=data["dishes"][0];print("Example safe dish:",item["name"],item["price"],item["eta_minutes"])
                add=await session.call_tool("add_to_cart",{"dish_id":item["id"],"quantity":1});assert add.structuredContent["ok"]
                preview=await session.call_tool("preview_order",{});assert preview.structuredContent["ok"]
                bad=await session.call_tool("place_order",{"confirmation_id":"invalid"});assert not bad.structuredContent["ok"]
                print("Checkout preview valid; invalid confirmation rejected. No order placed.")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--url",default="http://127.0.0.1:8000");asyncio.run(main(p.parse_args().url))
