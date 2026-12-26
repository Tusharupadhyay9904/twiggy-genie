"""One service: MCP at /mcp, REST Commerce API at /api, Genie web app at /."""
import json, os
from pathlib import Path
from mcp.server.fastmcp import FastMCP, Context
from pydantic import BaseModel
from starlette.responses import FileResponse, JSONResponse, StreamingResponse
import core, genie

mcp = FastMCP("twiggy", host="0.0.0.0", stateless_http=True)

class Dish(BaseModel):
    id: str; restaurant_id: str; name: str; price: int; veg_type: str; jain_friendly: bool
    spice_level: int; allergens: list[str]; eta_minutes: int; blocked: str | None
class Restaurant(BaseModel):
    id: str; name: str; cuisine: str; rating: float; price_band: int | None = None; dishes: list[Dish]
class Item(BaseModel):
    dish_id: str; name: str; qty: int; price: int
class Cart(BaseModel):
    items: list[Item]; total: int; needs_extra_confirmation: bool
class Preview(Cart):
    confirmation_id: str
class Order(BaseModel):
    order_id: str; status: str; items: list[Item]; total: int

def bearer(request):
    auth = request.headers.get("authorization", "")
    token = auth.removeprefix("Bearer ").strip() if auth.lower().startswith("bearer ") else ""
    if not token:
        raise ValueError("unauthorized")
    return core.user(token)

def me(ctx):
    return bearer(ctx.request_context.request)

@mcp.tool()
def search_restaurants(ctx: Context, query: str = "", cuisine: str = "", veg: bool = False, max_price: int | None = None,
                       min_rating: float = 0, max_eta: int | None = None, min_spice: int | None = None) -> list[Restaurant]:
    """Restaurants with dishes that are safe for this user."""
    return core.search_restaurants(me(ctx), query, cuisine, veg, max_price, min_rating, max_eta, min_spice)

@mcp.tool()
def get_menu(ctx: Context, restaurant_id: str) -> list[Dish]:
    """Full menu; 'blocked' says why a dish is not allowed."""
    return core.get_menu(me(ctx), restaurant_id)

@mcp.tool()
def add_to_cart(ctx: Context, dish_id: str, qty: int = 1) -> Cart:
    """Add qty of a dish; negative qty removes it."""
    return core.add_to_cart(me(ctx), dish_id, qty)

@mcp.tool()
def view_cart(ctx: Context) -> Cart:
    """Current cart."""
    return core.view_cart(me(ctx))

@mcp.tool()
def preview_order(ctx: Context) -> Preview:
    """Get a confirmation_id (valid 5 minutes). Show the preview and wait for the user's yes."""
    return core.preview_order(me(ctx))

@mcp.tool()
def place_order(ctx: Context, confirmation_id: str, extra_confirmation: bool = False) -> Order:
    """Only after the user said yes. extra_confirmation needs a second yes."""
    return core.place_order(me(ctx), confirmation_id, extra_confirmation)

@mcp.tool()
def track_order(ctx: Context, order_id: str) -> Order:
    """Order status."""
    return core.track_order(me(ctx), order_id)

@mcp.tool()
def cancel_order(ctx: Context, order_id: str) -> Order:
    """Cancel while PLACED or ACCEPTED."""
    return core.cancel_order(me(ctx), order_id)

def api(path, method, fn):
    async def handler(request):
        try:
            raw = await request.body()
            return JSONResponse(fn(request, json.loads(raw) if raw else {}))
        except (ValueError, KeyError, TypeError) as e:
            msg = str(e)
            return JSONResponse({"error": msg}, status_code=401 if msg == "unauthorized" else 400)
        except Exception as e:
            print("api error:", repr(e))
            return JSONResponse({"error": "request failed"}, status_code=400)
    mcp.custom_route(path, methods=[method])(handler)

PROFILE = ("diet", "allergens", "city", "budget", "address")
pick = lambda b: {k: b[k] for k in PROFILE if k in b}
api("/api/eval/token", "POST", lambda r, b: {"token": core.signup(pick(b))})
api("/api/signup", "POST", lambda r, b: {"token": core.signup(pick(b), b.get("email"), b.get("password"))})
api("/api/login", "POST", lambda r, b: {"token": core.login(b["email"], b["password"])})
api("/api/restaurants", "GET", lambda r, b: core.search_restaurants(
    bearer(r),
    r.query_params.get("q", ""),
    r.query_params.get("cuisine", ""),
    r.query_params.get("veg") == "true",
    int(r.query_params["max_price"]) if "max_price" in r.query_params else None,
    float(r.query_params.get("min_rating", 0)),
    int(r.query_params["max_eta"]) if "max_eta" in r.query_params else None,
    int(r.query_params["min_spice"]) if "min_spice" in r.query_params else None,
))
api("/api/restaurants/{id}/menu", "GET", lambda r, b: core.get_menu(bearer(r), r.path_params["id"]))
api("/api/cart", "GET", lambda r, b: core.view_cart(bearer(r)))
api("/api/cart", "POST", lambda r, b: core.add_to_cart(bearer(r), b["dish_id"], b.get("qty", 1)))
api("/api/orders/preview", "POST", lambda r, b: core.preview_order(bearer(r)))
api("/api/orders", "POST", lambda r, b: core.place_order(bearer(r), b["confirmation_id"], b.get("extra_confirmation", False)))
api("/api/orders/{id}", "GET", lambda r, b: core.track_order(bearer(r), r.path_params["id"]))
api("/api/orders/{id}/cancel", "POST", lambda r, b: core.cancel_order(bearer(r), r.path_params["id"]))

@mcp.custom_route("/", methods=["GET"])
async def home(request):
    return FileResponse(Path(__file__).parent / "index.html")

@mcp.custom_route("/chat", methods=["POST"])
async def chat(request):
    try:
        u = bearer(request)
    except ValueError:
        return JSONResponse({"error": "unauthorized"}, status_code=401)
    b = await request.json()
    token = request.headers.get("authorization", "").removeprefix("Bearer ").strip() or b.get("token", "")
    async def lines():
        try:
            async for e in genie.agent(token, b.get("text", "")):
                yield json.dumps(e) + "\n"
        except Exception as e:
            print("chat error:", repr(e))
            yield json.dumps({"type": "text", "text": "Error: check login and server logs."}) + "\n"
    return StreamingResponse(lines(), media_type="application/x-ndjson")

app = mcp.streamable_http_app()
from starlette.applications import Starlette
from starlette.applications import Starlette
from starlette.routing import Route, Mount
async def _home(request): return FileResponse(Path(__file__).parent / 'index.html')
_mcp_app = app
app = Starlette(routes=[Route('/', _home, methods=['GET']), Mount('/', app=_mcp_app)], lifespan=_mcp_app.router.lifespan_context)

