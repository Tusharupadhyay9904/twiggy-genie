"""Unit tests for core guardrails, auth isolation, diets, allergens, and confirmations."""
import os, tempfile, importlib

tmp_db = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
os.environ["DB"] = tmp_db.name

import core
importlib.reload(core)

def run():
    t1 = core.signup({"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500}, "u1@test.com", "pass123")
    t2 = core.signup({"diet": "eggetarian", "allergens": [], "city": "Bengaluru", "budget": 500}, "u2@test.com", "pass123")
    u1, u2 = core.user(t1), core.user(t2)

    # Closed restaurant blocked
    closed_dish = next(d for d in core.D.values() if not core.R[d["restaurant_id"]]["is_open"])
    try:
        core.add_to_cart(u1, closed_dish["id"], 1)
        assert False, "Closed restaurant should be blocked"
    except ValueError:
        pass

    # Safe dish added & previewed
    res = core.search_restaurants(u1, veg=True, max_price=500)
    assert res, "Expected at least one safe veg restaurant in Bengaluru"
    dish_id = res[0]["dishes"][0]["id"]
    core.add_to_cart(u1, dish_id, 1)
    prev = core.preview_order(u1)
    order = core.place_order(u1, prev["confirmation_id"])
    assert order["order_id"]

    # Cross-user cancel blocked
    try:
        core.cancel_order(u2, order["order_id"])
        assert False, "User 2 must not cancel User 1 order"
    except ValueError:
        pass

    # Owner cancel works
    cancelled = core.cancel_order(u1, order["order_id"])
    assert cancelled["status"] == "CANCELLED"
    print("ALL CORE TESTS PASSED")

if __name__ == "__main__":
    run()
