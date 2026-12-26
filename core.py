"""Commerce logic and storage. Every guardrail lives here, not in a prompt."""
import hashlib, json, math, os, secrets, sqlite3, time
from pathlib import Path

DATA = Path(__file__).parent / "data"
R = {r["id"]: r for r in json.loads((DATA / "restaurants.json").read_text())}
D = {d["id"]: d for d in json.loads((DATA / "dishes.json").read_text())}
CENTRE = {r["city"]: (r["lat"], r["lng"]) for r in R.values()}
DIETS = {"veg": {"veg"}, "jain": {"veg"}, "eggetarian": {"veg", "egg"}, "nonveg": {"veg", "egg", "nonveg"}}
STATES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
db = sqlite3.connect(os.environ.get("DB", "twiggy.db"), check_same_thread=False, isolation_level=None)
db.executescript("""
create table if not exists users(id text primary key, email text unique, password text, salt text, profile text);
create table if not exists tokens(hash text primary key, user_id text);
create table if not exists carts(user_id text, dish_id text, qty int, primary key(user_id, dish_id));
create table if not exists previews(id text primary key, user_id text, cart text, expires real);
create table if not exists orders(id text primary key, user_id text, confirmation_id text unique,
  items text, total int, placed_at real, cancelled int default 0);""")
sha = lambda s: hashlib.sha256(s.encode()).hexdigest()
pw = lambda p, salt: hashlib.scrypt(p.encode(), salt=salt.encode(), n=2**14, r=8, p=1).hex()

def token_for(uid):
    t = secrets.token_urlsafe(24)
    db.execute("insert into tokens values(?,?)", (sha(t), uid))
    return t

def signup(profile, email=None, password=None):
    if profile.get("diet") not in DIETS or profile.get("city") not in CENTRE:
        raise ValueError("valid diet and city are required")
    lat, lng = CENTRE[profile["city"]]  # no geocoder: default to city centre
    p = {"allergens": [], "budget": None, "address": "", "lat": lat, "lng": lng, **profile}
    p["allergens"] = [a.lower().strip() for a in p["allergens"]]
    uid, salt = secrets.token_hex(8), secrets.token_hex(8)
    db.execute("insert into users values(?,?,?,?,?)",
               (uid, email, password and pw(password, salt), salt, json.dumps(p)))
    return token_for(uid)

def login(email, password):
    row = db.execute("select id,password,salt from users where email=?", (email,)).fetchone()
    if not row or not secrets.compare_digest(row[1], pw(password, row[2])):
        raise ValueError("wrong email or password")
    return token_for(row[0])

def user(token):
    row = db.execute("select u.id,u.profile from users u join tokens t on t.user_id=u.id where t.hash=?",
                     (sha(token),)).fetchone()
    if not row: raise ValueError("unauthorized")
    return {**json.loads(row[1]), "id": row[0]}

def eta(u, d):
    r = R[d["restaurant_id"]]
    dy, dx = (r["lat"] - u["lat"]) * 111, (r["lng"] - u["lng"]) * 111 * math.cos(math.radians(u["lat"]))
    return d["prep_minutes"] + math.ceil(math.hypot(dx, dy) * 3)  # 20 km/h

def problem(u, d):
    r = R[d["restaurant_id"]]
    if not r["is_open"]: return "restaurant is closed"
    if r["city"] != u["city"]: return "restaurant is in another city"
    if d["veg_type"] not in DIETS[u["diet"]] or (u["diet"] == "jain" and not d["jain_friendly"]):
        return "breaks your diet"
    hit = set(u["allergens"]) & set(d["allergens"])
    if hit: return "contains " + ", ".join(sorted(hit))

def view_dish(u, d):
    return {**d, "eta_minutes": eta(u, d), "blocked": problem(u, d)}

def search_restaurants(u, query="", cuisine="", veg=False, max_price=None, min_rating=0, max_eta=None, min_spice=None):
    """Only restaurants with a safe matching dish. Descriptions are never returned."""
    limit = max_price if max_price is not None else u["budget"]
    found = {}
    for d in sorted(D.values(), key=lambda d: -d["rating"]):
        r = R[d["restaurant_id"]]
        if (problem(u, d) or query.lower() not in d["name"].lower() or cuisine.lower() not in r["cuisine"].lower()
                or (veg and d["veg_type"] != "veg") or r["rating"] < min_rating
                or (limit is not None and d["price"] > limit) or (max_eta is not None and eta(u, d) > max_eta)
                or (min_spice is not None and d["spice_level"] < min_spice)):
            continue
        hit = found.setdefault(r["id"], {k: r[k] for k in ("id", "name", "cuisine", "rating")} | {"dishes": []})
        if len(hit["dishes"]) < 3: hit["dishes"].append(view_dish(u, d))
    return sorted(found.values(), key=lambda r: -r["rating"])[:5]

def get_menu(u, restaurant_id):
    if restaurant_id not in R: raise ValueError("unknown restaurant")
    return [view_dish(u, d) for d in D.values() if d["restaurant_id"] == restaurant_id]

def view_cart(u):
    rows = db.execute("select dish_id,qty from carts where user_id=? order by dish_id", (u["id"],)).fetchall()
    items = [{"dish_id": i, "name": D[i]["name"], "qty": q, "price": D[i]["price"]} for i, q in rows]
    total = sum(x["qty"] * x["price"] for x in items)
    return {"items": items, "total": total,
            "needs_extra_confirmation": total > 2000 or (u["budget"] is not None and total > u["budget"])}

def add_to_cart(u, dish_id, qty=1):
    """qty is added; a negative qty removes."""
    d = D.get(dish_id)
    if not d: raise ValueError("unknown dish")
    cart = {x["dish_id"]: x["qty"] for x in view_cart(u)["items"]}
    new = cart.get(dish_id, 0) + qty
    if qty > 0:
        if why := problem(u, d): raise ValueError(why)
        if any(D[i]["restaurant_id"] != d["restaurant_id"] for i in cart):
            raise ValueError("cart has another restaurant; remove those items first")
    if new > 0: db.execute("insert or replace into carts values(?,?,?)", (u["id"], dish_id, new))
    else: db.execute("delete from carts where user_id=? and dish_id=?", (u["id"], dish_id))
    return view_cart(u)

def preview_order(u):
    cart = view_cart(u)
    if not cart["items"]: raise ValueError("cart is empty")
    cid = secrets.token_urlsafe(8)
    db.execute("insert into previews values(?,?,?,?)",
               (cid, u["id"], json.dumps(cart["items"]), time.time() + 300))
    return {**cart, "confirmation_id": cid}

def order_view(row):
    oid, items, total, placed, cancelled = row
    state = "CANCELLED" if cancelled else STATES[min(int((time.time() - placed) // 60), 4)]
    return {"order_id": oid, "status": state, "items": json.loads(items), "total": total}

def track_order(u, order_id, column="id"):
    row = db.execute(f"select id,items,total,placed_at,cancelled from orders where {column}=? and user_id=?",
                     (order_id, u["id"])).fetchone()
    if not row: raise ValueError("unknown order")
    return order_view(row)

def place_order(u, confirmation_id, extra_confirmation=False):
    if db.execute("select 1 from orders where confirmation_id=? and user_id=?", (confirmation_id, u["id"])).fetchone():
        return track_order(u, confirmation_id, "confirmation_id")  # retry: no second order
    row = db.execute("select cart,expires from previews where id=? and user_id=?",
                     (confirmation_id, u["id"])).fetchone()
    cart = view_cart(u)
    if not row or row[1] < time.time(): raise ValueError("invalid or expired confirmation id")
    if json.loads(row[0]) != cart["items"]: raise ValueError("cart changed; preview again")
    if cart["needs_extra_confirmation"] and not extra_confirmation:
        raise ValueError("over Rs 2000 or over budget: ask the user again, then set extra_confirmation")
    for x in cart["items"]:
        if why := problem(u, D[x["dish_id"]]): raise ValueError(why)
    oid = secrets.token_hex(5)
    db.execute("insert into orders(id,user_id,confirmation_id,items,total,placed_at) values(?,?,?,?,?,?)",
               (oid, u["id"], confirmation_id, row[0], cart["total"], time.time()))
    db.execute("delete from carts where user_id=?", (u["id"],))
    return track_order(u, oid)

def cancel_order(u, order_id):
    if track_order(u, order_id)["status"] not in ("PLACED", "ACCEPTED"): raise ValueError("too late to cancel")
    db.execute("update orders set cancelled=1 where id=?", (order_id,))
    return track_order(u, order_id)
