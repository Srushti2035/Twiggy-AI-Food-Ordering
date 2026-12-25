"""Twiggy MCP server. Runs separately from the commerce API."""
import os, httpx
from mcp.server.fastmcp import FastMCP
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount
from mcp.server.transport_security import TransportSecuritySettings

BACKEND=os.getenv("BACKEND_URL","http://localhost:8000")
mcp=FastMCP("Twiggy Food Ordering", stateless_http=True)

def headers(token): return {"Authorization":f"Bearer {token}"}
async def api(method,path,token,body=None,params=None):
    async with httpx.AsyncClient(base_url=BACKEND,timeout=20) as client:
        r=await client.request(method,path,headers=headers(token),json=body,params=params)
        try: data=r.json()
        except Exception: data={"detail":r.text}
        if r.is_error: raise ValueError(data.get("detail","Commerce API error"))
        return data

@mcp.tool()
async def search_restaurants(token:str, city:str|None=None, cuisine:str|None=None,
                             veg:bool|None=None, max_price:int|None=None,
                             min_rating:float|None=None)->dict:
    """Search restaurants by city, cuisine, vegetarian availability, price band and rating."""
    return await api("GET","/api/restaurants",token,params={k:v for k,v in locals().copy().items() if k in ["city","cuisine","veg","max_price","min_rating"] and v is not None})

@mcp.tool()
async def get_menu(token:str, restaurant_id:str)->dict:
    """Get the menu for a restaurant ID such as R001."""
    return await api("GET",f"/api/restaurants/{restaurant_id}/menu",token)

@mcp.tool()
async def add_to_cart(token:str, dish_id:str, quantity:int=1)->dict:
    """Add a dish to the authenticated user's cart; backend enforces diet and allergen rules."""
    return await api("POST","/api/cart/items",token,{"dish_id":dish_id,"quantity":quantity})

@mcp.tool()
async def view_cart(token:str)->dict:
    """View the authenticated user's cart."""
    return await api("GET","/api/cart",token)

@mcp.tool()
async def preview_order(token:str, acknowledge_over_2000:bool=False)->dict:
    """Validate and preview the cart. Returns a short-lived confirmation ID."""
    return await api("POST","/api/orders/preview",token,{"acknowledge_over_2000":acknowledge_over_2000})

@mcp.tool()
async def place_order(token:str, confirmation_id:str)->dict:
    """Place an order only with a valid, unexpired confirmation ID from preview_order."""
    return await api("POST","/api/orders/place",token,{"confirmation_id":confirmation_id})

@mcp.tool()
async def track_order(token:str, order_id:str)->dict:
    """Track an order; demo simulator advances the order lifecycle."""
    return await api("GET",f"/api/orders/{order_id}",token)

@mcp.tool()
async def cancel_order(token:str, order_id:str)->dict:
    """Cancel an order while it is still PLACED or ACCEPTED."""
    return await api("POST",f"/api/orders/{order_id}/cancel",token)

# Mount official MCP Streamable HTTP transport at /mcp.
app = mcp.streamable_http_app()
