import io
import os
import sys
import tempfile
from datetime import date, timedelta

os.environ["DINNER_DATA"] = tempfile.mkdtemp()
sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import db, ha, main
from app import ingredients as ing


@pytest.fixture
def c():
    if os.path.exists(db.DB_PATH):
        os.remove(db.DB_PATH)
    with TestClient(main.app) as client:
        yield client


WEEK = main.week_of(date.today())


def day(n):
    return (WEEK + timedelta(days=n)).isoformat()


def recipe(c, name, ingredients, servings=2, **kw):
    r = c.post("/api/recipes", json={"name": name, "ingredients": ingredients, "servings": servings, **kw})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def plan(c, rid, n=0, servings=2, **kw):
    r = c.post("/api/plan", json={"date": day(n), "recipe_id": rid, "servings": servings, **kw})
    assert r.status_code == 200, r.text
    return r.json()["id"]


def shop(c, week=WEEK):
    return {i["key"]: i for i in c.get(f"/api/shopping?week={week}").json()["items"]}


@pytest.mark.parametrize("line,qty,unit,name", [
    ("500g beef mince", 500, "g", "beef mince"),
    ("1.5kg potatoes", 1500, "g", "potatoes"),
    ("2 x 400g tins chopped tomatoes", 2, "400g tin", "chopped tomatoes"),
    ("400g can chopped tomatoes", 1, "400g tin", "chopped tomatoes"),
    ("1 tin (400g) kidney beans, drained", 1, "400g tin", "kidney beans"),
    ("1½ tsp cumin", 1.5, "tsp", "cumin"),
    ("1 1/2 tbsp olive oil", 4.5, "tsp", "olive oil"),
    ("3 garlic cloves, crushed", 3, "clove", "garlic"),
    ("2 cloves of garlic", 2, "clove", "garlic"),
    ("a handful of basil leaves", 1, "handful", "basil leaves"),
    ("Handful of basil leaves", 1, "handful", "basil leaves"),
    ("Juice of 1 lemon", 1, "", "lemon"),
    ("2 large onions, finely chopped", 2, "", "large onions"),
    ("salt to taste", None, "", "salt"),
    ("7up", 7, "", "up"),
])
def test_parse(line, qty, unit, name):
    p = ing.parse(line)
    assert (p["qty"], p["unit"], p["name"]) == (pytest.approx(qty) if qty else qty, unit, name)


@pytest.mark.parametrize("junk", ["", "   ", "#", "-", "1", "1/0 eggs", "½", "()", ",", "x", "2 x", "1 tin", "#:", "🍕", "1" * 400 + "g flour", "<b>x</b>"])
def test_parse_survives_junk(junk):
    for p in ing.parse_text(junk):
        ing.scaled(p, 2), ing.combine([(p, 2, "x")])


def test_scaling():
    assert ing.scaled(ing.parse("2 onions, chopped"), .5) == "1 onion, chopped"
    assert ing.scaled(ing.parse("1 onion"), 2) == "2 onions"
    assert ing.scaled(ing.parse("1 tsp cumin"), 3) == "1 tbsp cumin"
    assert ing.scaled(ing.parse("Some  parsley"), 3) == "Some parsley"


@pytest.mark.parametrize("name,aisle", [
    ("olive oil", "Oils & sauces"), ("black olives", "Tins & jars"), ("coconut milk", "Tins & jars"),
    ("milk", "Dairy & eggs"), ("ground beef", "Meat & fish"), ("ground cumin", "Herbs, spices & baking"),
    ("burger buns", "Bakery"), ("butternut squash", "Fruit & veg"), ("egg noodles", "Pasta, rice & grains"),
    ("bin bags", "Household"), ("flux capacitor", "Other")])
def test_aisles(name, aisle):
    assert ing.guess_aisle(name) == aisle


def test_shopping_adds_up_and_scales(c):
    a = recipe(c, "Bolognese", "500g beef mince\n1 onion\n2 garlic cloves\nsalt\n200ml boiling water", servings=4)
    b = recipe(c, "Chilli", "250g beef mince\n2 large onions, diced\n1 tin kidney beans", servings=2)
    plan(c, a, 0, servings=2)
    plan(c, b, 1, servings=4)
    s = shop(c)
    assert s["beef mince"]["amount"] == "750g"
    assert s["beef mince"]["sources"] == ["Bolognese", "Chilli"]
    assert (s["onion"]["name"], s["onion"]["amount"]) == ("onions", "5")  # 0.5 + 4, rounded up
    assert s["salt"]["state"] == "have"
    assert "boiling water" not in s
    assert shop(c, WEEK + timedelta(days=7)) == {}


def test_tick_comes_back_only_when_more_is_needed(c):
    a = recipe(c, "A", "500g mince")
    first, second = plan(c, a, 0), plan(c, a, 1)
    c.put("/api/shopping/state", json={"week": day(0), "key": "mince", "state": "done"})
    assert shop(c)["mince"]["state"] == "done"
    c.delete(f"/api/plan/{second}")
    assert shop(c)["mince"]["state"] == "done"
    plan(c, a, 1), plan(c, a, 2)
    assert (shop(c)["mince"]["state"], shop(c)["mince"]["more"]) == ("", True)


def test_staples_and_aisle_are_remembered(c):
    plan(c, recipe(c, "A", "1 tbsp olive oil"))
    c.put("/api/shopping/item", json={"key": "olive oil", "staple": True, "aisle": "Other"})
    assert (shop(c)["olive oil"]["state"], shop(c)["olive oil"]["aisle"]) == ("have", "Other")
    c.put("/api/shopping/state", json={"week": day(0), "key": "olive oil", "state": "need"})
    assert shop(c)["olive oil"]["state"] == ""
    assert c.put("/api/shopping/item", json={"key": "olive oil", "aisle": "Nope"}).status_code == 400


def test_extras_carry_over_until_ticked(c):
    last, nxt = (WEEK - timedelta(days=7)).isoformat(), WEEK + timedelta(days=7)
    x = c.post("/api/extras", json={"week": last, "text": "bin bags"}).json()["id"]
    assert shop(c)[f"extra-{x}"]["aisle"] == "Household"
    c.put(f"/api/extras/{x}", json={"done": True, "week": day(0)})
    assert shop(c)[f"extra-{x}"]["state"] == "done"
    assert f"extra-{x}" not in shop(c, nxt)


def test_deleting_a_recipe_keeps_the_day(c):
    a = recipe(c, "Curry", "1 onion", tags=["Quick", "quick", " "])
    assert c.get(f"/api/recipes/{a}").json()["tags"] == ["Quick"]
    plan(c, a, 0)
    assert c.delete(f"/api/recipes/{a}").status_code == 200
    e = c.get("/api/plan").json()["days"][0]["entries"][0]
    assert (e["name"], e["recipe_id"]) == ("Curry", None)
    assert shop(c) == {}


def test_recipe_view_and_bad_input(c):
    a = recipe(c, "Soup", "Base:\n1 leek", steps="1. Chop.\n\n2) Boil for 10 minutes.\n200ml water goes in")
    r = c.get(f"/api/recipes/{a}?servings=4").json()
    assert r["lines"] == [{"heading": True, "text": "Base"}, {"heading": False, "text": "2 leeks"}]
    assert r["method"] == ["Chop.", "Boil for 10 minutes.", "200ml water goes in"]
    assert c.post("/api/recipes", json={"name": "  "}).status_code == 400
    assert c.post("/api/recipes", json={"name": "x", "servings": 0}).status_code == 422
    assert c.post("/api/plan", json={"date": day(0)}).status_code == 400
    assert c.get("/api/recipes/999").status_code == 404


def test_photos(c):
    a = recipe(c, "Pie", "")
    buf = io.BytesIO()
    Image.new("RGBA", (3000, 2000), (200, 80, 40, 255)).save(buf, "PNG")
    r = c.post(f"/api/recipes/{a}/photos", files=[("files", ("pie.png", buf.getvalue(), "image/png"))])
    pid = r.json()["ids"][0]
    assert Image.open(io.BytesIO(c.get(f"/api/photos/{pid}").content)).size == (2048, 1365)
    assert c.post(f"/api/recipes/{a}/photos", files=[("files", ("x.jpg", b"nope", "image/jpeg"))]).status_code == 400
    c.delete(f"/api/recipes/{a}")
    assert os.listdir(db.PHOTOS_DIR) == []


def test_sensors(c):
    assert [x[1] for x in main.sensors()] == ["Nothing planned", "Nothing planned", 0]
    a = recipe(c, "Curry", "1 onion\n# Rice\n200g rice", servings=2, prep_min=10, cook_min=20, steps="1. Fry.\n2. " + "x" * 9999)
    c.post("/api/plan", json={"date": date.today().isoformat(), "recipe_id": a, "servings": 4})
    c.post("/api/plan", json={"date": date.today().isoformat(), "title": "Salad"})
    (_, name, full), (_, state, attrs), (_, n, items) = main.sensors()
    assert (name, full["also"], full["servings"], full["written_for"]) == ("Curry", ["Salad"], 4, 2)
    assert full["ingredients"] == [{"heading": False, "text": "2 onions"}, {"heading": True, "text": "Rice"}, {"heading": False, "text": "400g rice"}]
    assert (full["method"], full["cut_short"]) == (["Fry."], True)
    assert (state, attrs["total_minutes"], attrs["ingredients"]) == ("Curry, Salad", 30, ["2 onions", "400g rice"])
    assert (n, items["items"]) == (2, ["onions (2)", "rice (400g)"])


@pytest.mark.parametrize("first,want", [("monday", 0), ("saturday", 5), ("sunday", 6)])
def test_week_start(monkeypatch, first, want):
    monkeypatch.setattr(main, "options", lambda: {**main.DEFAULTS, "week_starts": first})
    for i in range(14):
        d = date(2026, 12, 26) + timedelta(days=i)
        assert main.week_of(d).weekday() == want and 0 <= (d - main.week_of(d)).days < 7


def test_page_is_served(c):
    r = c.get("/")
    assert "{{VERSION}}" not in r.text and main.ASSETS in r.text


def test_random_dinner_never_repeats_in_the_week(c):
    assert c.post("/api/plan/random", json={"date": day(0)}).status_code == 409
    meals = {recipe(c, "A", "", tags=["meal"]), recipe(c, "B", ""), recipe(c, "C", "", tags=["Snack", "Meal"]), recipe(c, "D", "", tags=["quick"])}
    recipe(c, "Brownies", "", tags=["dessert"])
    lunch = recipe(c, "E", "", tags=["Meal"])
    plan(c, lunch, 6, slot="lunch")
    got = [c.post("/api/plan/random", json={"date": day(n)}).json() for n in range(4)]
    assert {g["recipe_id"] for g in got} == meals
    r = c.post("/api/plan/random", json={"date": day(4)})
    assert r.status_code == 409 and "already on" in r.json()["detail"]
    # another week starts afresh
    assert c.post("/api/plan/random", json={"date": day(7)}).status_code == 200


def test_rolling_again_replaces_the_dinner(c):
    a, b = recipe(c, "A", ""), recipe(c, "B", "")
    e = plan(c, a, 2, servings=5, note="defrost A")
    assert c.post("/api/plan/random", json={"date": day(2), "replace": e}).json()["recipe_id"] == b
    entries = c.get("/api/plan").json()["days"][2]["entries"]
    assert [(x["name"], x["servings"], x["note"]) for x in entries] == [("B", 5, "")]
    assert c.post("/api/plan/random", json={"date": day(2), "replace": 999}).status_code == 404


def test_nutrition_is_kept_and_reaches_the_plan(c):
    a = recipe(c, "A", "", kcal=500, protein=30.5, carbs=0)
    r = c.get(f"/api/recipes/{a}?servings=8").json()
    assert (r["kcal"], r["protein"], r["carbs"], r["fat"]) == (500, 30.5, 0, None)  # per serving, so never scaled
    plan(c, a, 0)
    assert c.get("/api/plan").json()["days"][0]["entries"][0]["protein"] == 30.5
    assert c.post("/api/recipes", json={"name": "x", "kcal": -1}).status_code == 422


def test_upgrades_an_older_database(c):
    a = recipe(c, "Old one", "1 onion")
    with db.connect() as con:
        for col in ("kcal", "protein", "carbs", "fat"):
            con.execute(f"ALTER TABLE recipes DROP COLUMN {col}")
    db.init(), db.init()
    r = c.get(f"/api/recipes/{a}").json()
    assert (r["name"], r["kcal"], r["estimated"]) == ("Old one", 30, True)  # 1 onion for 2
