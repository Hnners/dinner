import pytest

from app import nutrition as n
from tests.test_dinner import c, day, plan, recipe  # noqa: F401


def one(line, fixes=None):
    return n.work_out(line, 1, fixes or {})[1][0]


def test_food_list_is_sane():
    for f in n.FOODS.values():
        assert 0 <= f["kcal"] <= 902 and f["names"], f["name"]
        assert f["protein"] + f["carbs"] + f["fat"] <= 101, f["name"]


def test_every_name_finds_its_own_food():
    for f in n.FOODS.values():
        for name in f["names"]:
            assert n.match(name) is f, name


@pytest.mark.parametrize("name,food", [
    ("skinless boneless chicken breasts", "Chicken breast, no skin"), ("mature cheddar", "Cheddar"), ("coconut milk", "Coconut milk"),
    ("olive oil or butter", "Olive oil"), ("tuna in spring water", "Tuna, tinned"), ("broccoli florets", "Broccoli"),
    ("large red onions", "Onion"), ("butter beans", "White beans, tinned"), ("peanut butter", "Peanut butter"), ("rice vinegar", "Vinegar"),
    ("chicken stock", "Stock, chicken"), ("sun-dried tomatoes", "Sun-dried tomatoes"), ("goat's cheese", "Goat's cheese"), ("tomatoes on the vine", "Tomato"),
])
def test_matches(name, food):
    assert n.match(name)["name"] == food


@pytest.mark.parametrize("name", ["halloumi", "light coconut milk", "oat milk", "vegan mince", "tomato soup", "chicken seasoning",
                                  "garlic bread", "cooked quinoa", "low-fat yogurt", "dairy-free butter", "", "flux capacitor"])
def test_admits_what_it_does_not_know(name):
    assert n.match(name) is None


@pytest.mark.parametrize("line,grams", [
    ("500g beef mince", 500), ("2 onions", 300), ("1 tbsp olive oil", 13.7), ("1 x 400g tin chickpeas", 240), ("1 tin chickpeas", 240),
    ("2 x 400g tins chopped tomatoes", 800), ("2 chicken breasts (about 300g)", 300), ("2 chicken breasts (150g each)", 300),
    ("2-4 carrots", 240), ("1 bulb garlic", 40), ("3 garlic cloves", 12), ("100ml double cream", 100), ("8oz butter", 226.8),
])
def test_weights(line, grams):
    assert one(line)["grams"] == pytest.approx(grams, abs=.2)


@pytest.mark.parametrize("line,status", [("salt", "nothing"), ("parsley, to garnish", "nothing"), ("crusty bread, to serve", "no amount"),
                                         ("250g halloumi", "unknown"), ("2 packs beef mince", "no weight"), ("light coconut milk 400ml", "unknown")])
def test_says_why_not(line, status):
    assert one(line)["status"] == status


def test_close_to_a_published_figure():
    """A typical bolognese for 6, near enough the 600-650 kcal such recipes are usually given."""
    figures, _ = n.work_out("""1 tbsp olive oil
4 rashers smoked streaky bacon
2 medium onions
2 carrots
2 celery sticks
2 garlic cloves
500g beef mince
2 x 400g tins plum tomatoes
2 tbsp tomato puree
1 beef stock cube
125ml red wine
75g parmesan
400g spaghetti""", 6, {})
    assert 580 < figures["kcal"] < 720 and 28 < figures["protein"] < 40


def test_corrections():
    assert one("200g halloumi", {"halloumi": {"kind": "own", "kcal": 320, "protein": 22, "carbs": 2, "fat": 25, "each": None}})["kcal"] == 640
    assert one("500g beef mince", {"beef mince": {"kind": "food", "food": "Beef mince, lean (5% fat)", "each": None}})["kcal"] == 685
    assert one("2 onions", {"onion": {"kind": "food", "food": "Onion", "each": 100}})["grams"] == 200
    assert one("2 onions", {"onion": {"kind": "skip"}})["status"] == "nothing"


def test_own_figures_beat_estimates(c):
    a = recipe(c, "Mince", "500g beef mince\n250g halloumi", servings=2)
    b = recipe(c, "Known", "500g beef mince", kcal=100)
    e = recipe(c, "Empty", "")
    r = c.get(f"/api/recipes/{a}").json()
    assert (r["kcal"], r["estimated"], r["missing"]) == (635, True, ["halloumi"])
    assert c.get(f"/api/recipes/{a}?servings=6").json()["kcal"] == 635  # per serving, whoever's coming
    k = c.get(f"/api/recipes/{b}").json()
    assert (k["kcal"], k["protein"], k["estimated"], k["working"]) == (100, None, False, [])
    assert c.get(f"/api/recipes/{e}").json()["kcal"] is None
    plan(c, a, 0, servings=4)
    x = c.get("/api/plan").json()["days"][0]["entries"][0]
    assert (x["kcal"], x["servings"], x["missing"]) == (635, 4, ["halloumi"]) and "ingredients" not in x
    assert c.put("/api/food-match", json={"key": "halloumi", "kind": "own", "kcal": 320}).status_code == 200
    assert c.get(f"/api/recipes/{a}").json()["kcal"] == 1035
    c.put("/api/food-match", json={"key": "halloumi", "kind": "auto"})
    assert c.get(f"/api/recipes/{a}").json()["kcal"] == 635
    assert c.put("/api/food-match", json={"key": "x", "kind": "food", "food": "nope"}).status_code == 400
    assert c.put("/api/food-match", json={"key": "x", "kind": "own"}).status_code == 400
