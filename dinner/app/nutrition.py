"""Estimating a recipe's calories and macros from its ingredients.

foods.json holds UK ingredient names, figures per 100g from the US Department of Agriculture's
FoodData Central (SR Legacy), and typical weights for things counted rather than weighed.
See tools/foods.txt. It would rather say it doesn't know a food than guess at a wrong one.
"""
import json
import os
import re
from functools import lru_cache

from . import ingredients as ing

MACROS = ("kcal", "protein", "carbs", "fat")

with open(os.path.join(os.path.dirname(__file__), "foods.json"), encoding="utf-8") as f:
    FOODS = {x["name"]: x for x in json.load(f)}


def _tokens(name):
    name = re.sub(r"['’]", "", name.lower())
    words = re.findall(r"[^\W_]+%?", name)
    return tuple({"oats": "oat", "greens": "green"}.get(w) or ing.singular(w) for w in words)


NAMES = {_tokens(n): food for food in FOODS.values() for n in food["names"]}
LONGEST = max(map(len, NAMES))

NOTHING = {_tokens(n) for n in (
    "salt", "sea salt", "table salt", "sea salt flakes", "salt and pepper", "salt and black pepper", "salt & pepper", "seasoning",
    "salt and freshly ground black pepper", "pepper and salt", "water", "boiling water", "cold water", "warm water", "hot water",
    "ice", "ice cubes", "bicarbonate of soda", "baking soda", "food colouring", "cooking spray", "cream of tartar")}
# Words that may follow the food without changing what it is: 'broccoli florets', 'parmesan shavings'
AFTER = set(_tokens("fillet joint leaf stick stalk sheet piece chunk cube floret shaving spear bulb wedge strip pod half ring slice pack mix"))
AFTER -= {"mix"}
# Foods the list doesn't have, whose names contain one it does
UNKNOWN = re.compile(r"\b(?:vegan|vegetarian|veggie|quorn|plant.based|meat.free|dairy.free|sugar.free|diet|substitute|alternative|"
                     r"(?:oat|soya?|rice|cashew|hazelnut) milk|(?:coconut|soya?) yogh?urt|half.fat|(?:garlic|banana|corn|ginger) ?bread|ginger beer)\b", re.I)
LIGHTER = {"light", "lighter", "low", "reduced", "free", "0%"}
SIZE = {"small": .7, "medium": 1, "large": 1.35, "big": 1.35}
DEFAULT_GRAMS = {"pinch": .4, "dash": 1, "handful": 30, "knob": 15, "drizzle": 5, "splash": 15, "sprig": 1, "slice": 30, "tin": 400}
SAME_AS_EACH = {"piece", "fillet", "head", "stick", "stalk", "bulb", "ball", "leaf", "nest", "sheet", "cube"}


@lru_cache(4096)
def match(name):
    """The food an ingredient is, or None. The longest name that fits wins, so 'coconut milk' isn't milk."""
    if UNKNOWN.search(name):
        return None
    words = tuple(w for w in _tokens(name) if w not in SIZE)
    # 'tuna in spring water', 'olive oil or butter': what comes first is the food
    for stops in (("in", "for", "with", "from", "or", "plus"), (), ("on", "and")):
        cut = next((i for i, w in enumerate(words) if i and w in stops), len(words))
        food = _match(words[:cut])
        if food:
            return food
    return None


def _match(words):
    for size in range(min(LONGEST, len(words)), 0, -1):
        for start in range(len(words) - size, -1, -1):
            food = NAMES.get(words[start:start + size])
            rest = words[start + size:]
            if food is None or not set(rest) <= AFTER:
                continue
            others = set(words[:start]) | set(rest)
            if others & LIGHTER and not others & {"range"}:
                return None  # 'light coconut milk' is nothing like the ordinary one
            if others & {"cooked", "leftover"} and re.search(r"dried|dry|uncooked", food["name"]):
                return None
            return food
    return None


def grams(p, food, each=None):
    """What an ingredient line weighs in grams, or None if there's no telling."""
    qty = (p["qty"] + (p["qty_max"] or p["qty"])) / 2
    unit, known = p["unit"], food.get("grams", {})
    if unit == "g":
        return qty
    if unit in ("ml", "tsp", "cup"):
        return qty * {"ml": 1, "tsp": 5, "cup": 240}[unit] * known.get("ml", 1)
    m = re.match(r"([\d.]+)(g|kg|ml|l|cl|oz|cm) (\w+)$", unit)
    if m:
        n = float(m.group(1))
        if m.group(2) == "cm":
            return qty * n * known["cm"] if "cm" in known else None
        drained = known.get("drain", 1) if m.group(3) in ("tin", "jar") else 1
        return qty * n * {"g": 1, "kg": 1000, "ml": 1, "l": 1000, "cl": 10, "oz": 28.35}[m.group(2)] * drained
    if each:
        return qty * each
    if not unit:
        # '2 chicken breasts (about 300g)', '4 fillets (150g each)'
        m = re.search(r"([\d.]+)\s*(g|kg)\b(\s*each)?", p["note"])
        if m:
            w = float(m.group(1).strip(".") or 0) * (1000 if m.group(2) == "kg" else 1)
            return w * qty if m.group(3) or "each" in p["note"] else w
        if "each" not in known:
            return None
        size = next((SIZE[w] for w in p["name"].lower().split() if w in SIZE), 1)
        return qty * known["each"] * size
    per = known.get(unit)
    if per is None and unit in SAME_AS_EACH:
        per = known.get("each")
    if per is None:
        per = DEFAULT_GRAMS.get(unit)
    return None if per is None else qty * per


def work_out(text, servings, fixes):
    """Per-serving figures and the working behind them. fixes is {ingredient key: a food_match row}."""
    lines, total, counted = [], dict.fromkeys(MACROS, 0.0), 0
    for p in ing.parse_text(text):
        if p["heading"] or not p["name"]:
            continue
        key = ing.key_of(p["name"])
        fix = fixes.get(key) or {}
        line = {"key": key, "name": p["name"], "text": p["raw"], "food": None, "grams": None, "kcal": None, "status": "ok", "fixed": bool(fix)}
        lines.append(line)
        if fix.get("kind") == "skip" or (not fix and _tokens(p["name"]) in NOTHING):
            line["status"] = "nothing"
            continue
        if fix.get("kind") == "own":
            food = {"name": "Your own figures", "grams": (match(p["name"]) or {}).get("grams", {}), **{k: fix[k] or 0 for k in MACROS}}
        else:
            food = FOODS.get(fix.get("food") or "") or match(p["name"])
            if food and food["name"] == "Chicken thigh, no skin" and re.search(r"skin.on|bone.in", p["raw"], re.I):
                food = FOODS["Chicken thigh, skin on"]
        if food:
            line["food"] = food["name"]
        if p["qty"] is None:
            # 'crusty bread, to serve' matters; 'parsley, to garnish' doesn't
            if food:
                line["status"] = "no amount" if food["kcal"] >= 100 and not food.get("minor") else "nothing"
            else:
                line["status"] = "nothing" if re.search(r"serve|garnish|decorate|taste|optional", p["raw"], re.I) else "unknown"
            continue
        if not food:
            line["status"] = "unknown"
            continue
        g = grams(p, food, fix.get("each"))
        if g is None:
            line["status"] = "no weight"
            continue
        counted += 1
        line["grams"] = round(g, 1)
        line["kcal"] = round(g * food["kcal"] / 100)
        for k in MACROS:
            total[k] += g * (food[k] or 0) / 100
    if not counted:
        return None, lines
    return {k: round(v / servings, 1) for k, v in total.items()}, lines


@lru_cache(1024)
def _cached(text, servings, fixes):
    figures, lines = work_out(text, servings, json.loads(fixes))
    return figures, [x["name"] for x in lines if x["status"] in ("unknown", "no weight", "no amount")]


def fill_in(recipe, fixes):
    """Give a recipe estimated figures if it has none of its own. fixes is JSON, so results can be remembered."""
    recipe["estimated"], recipe["missing"] = False, []
    if all(recipe[k] is None for k in MACROS):
        figures, missing = _cached(recipe["ingredients"], recipe["servings"], fixes)
        if figures:
            recipe.update(figures, estimated=True, missing=list(missing))
