"""Reading ingredient lines, scaling them, and adding them up for the shopping list.

"2 x 400g tins chopped tomatoes, drained" -> qty 2, unit "400g tin", name "chopped tomatoes", note "drained"
"""
import math
import re

FRACTIONS = {"½": 1 / 2, "¼": 1 / 4, "¾": 3 / 4, "⅓": 1 / 3, "⅔": 2 / 3, "⅛": 1 / 8, "⅜": 3 / 8, "⅝": 5 / 8, "⅞": 7 / 8}

# Measured units: spelling -> (base unit, how many base units)
MEASURES = {}
for _base, _factor, _names in (
    ("g", 1, "g gram grams gm gms"), ("g", 1000, "kg kilo kilos kilogram kilograms"),
    ("g", 28.35, "oz ounce ounces"), ("g", 453.6, "lb lbs pound pounds"),
    ("ml", 1, "ml millilitre millilitres milliliter milliliters"), ("ml", 10, "cl"),
    ("ml", 1000, "l litre litres liter liters ltr"), ("ml", 568, "pint pints pt"),
    ("tsp", 1, "tsp tsps teaspoon teaspoons"), ("tsp", 3, "tbsp tbsps tbs tablespoon tablespoons"),
    ("cup", 1, "cup cups"),
):
    for _n in _names.split():
        MEASURES[_n] = (_base, _factor)

# Counted units: spelling -> singular
COUNTS = {"can": "tin", "cans": "tin", "packet": "pack", "packets": "pack", "pkt": "pack", "leaves": "leaf", "pouches": "pouch", "glasses": "glass",
          "bunches": "bunch", "pinches": "pinch", "dashes": "dash", "loaves": "loaf"}
for _n in ("tin jar pack bag ball tub bottle carton pot block sachet punnet bunch handful pinch dash clove slice "
           "stick sprig rasher fillet piece head cube sheet knob drizzle splash loaf bulb nest pouch tube glass bar ring stalk").split():
    COUNTS[_n] = _n
    COUNTS.setdefault(_n + "s", _n)
CONTAINERS = "tins?|cans?|jars?|packs?|packets?|bags?|balls?|tubs?|bottles?|cartons?|pots?|blocks?|sachets?|punnets?|pieces?|knobs?|pouch(?:es)?|tubes?|bars?"

SIZES = "large|medium|small|big|heaped|level|generous|good|rounded"
PREP = ("chopped|diced|sliced|crushed|grated|peeled|beaten|minced|melted|drained|softened|halved|quartered|"
        "shredded|trimmed|rinsed|cubed|deseeded|zested|juiced|torn|toasted|picked|stoned|pitted|cored|scrubbed|"
        "removed|separated|squashed|bashed|defrosted|thawed|cut")
ADVERBS = "finely|roughly|thinly|thickly|freshly|coarsely|lightly|very finely"
NUM = r"(?:\d+(?:[.,]\d+)?\s*[½¼¾⅓⅔⅛⅜⅝⅞]|\d+\s+\d+/\d+|\d+/\d+|\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?|[½¼¾⅓⅔⅛⅜⅝⅞])"
UNIT_WORDS = "|".join(sorted(set(MEASURES) | set(COUNTS), key=len, reverse=True))

RE_SIZED = re.compile(rf"^(?:({NUM})\s*(?:x|×)?\s+)?({NUM}\s*(?:g|kg|ml|l|cl|oz|cm))\s+({CONTAINERS})\b\s*(?:of\s+)?(.*)$", re.I)
RE_TIMES = re.compile(rf"^({NUM})\s*(?:x|×)\s*({NUM}\s*(?:g|kg|ml|l|cl|oz|cm))\s*({CONTAINERS})\b\s*(?:of\s+)?(.*)$", re.I)
RE_QTY = re.compile(rf"^({NUM})(?:\s*(?:-|–|to)\s*({NUM}))?\s*(.*)$", re.I)
RE_UNIT = re.compile(rf"^(?:(?:{SIZES})\s+)?({UNIT_WORDS})\b\.?\s*(?:of\s+)?(.*)$", re.I)
RE_PAREN_SIZE = re.compile(r"^\(\s*(\d+\s*(?:g|kg|ml|l|oz))\s*\)\s*(?:of\s+)?(.*)$", re.I)
RE_JUICE = re.compile(rf"^((?:finely\s+grated\s+)?(?:juice|zest|zest and juice|juice and zest))\s+of\s+(?:({NUM})|an?)\s+(.+)$", re.I)


def number(s):
    s = s.strip()
    if s and s[-1] in FRACTIONS:
        return (float(s[:-1].replace(",", ".")) if s[:-1].strip() else 0) + FRACTIONS[s[-1]]
    if "/" in s:
        whole, _, frac = s.rpartition(" ")
        a, b = frac.split("/")
        return (float(whole) if whole.strip() else 0) + (float(a) / float(b) if float(b) else 0)
    return float(s.replace(",", ""))


def _split_note(name):
    """Pull the preparation off the name: 'onions, finely chopped' -> ('onions', 'finely chopped')."""
    brackets = re.findall(r"\(([^)]*)\)", name)
    name = re.sub(r"\s+", " ", re.sub(r"\([^)]*\)", " ", name)).replace(" ,", ",").strip()
    name, _, rest = name.partition(",")
    trailing = []
    for rx in (r"\s+((?:to taste|to serve|to garnish|for frying|for greasing|for dusting|for the pan|at room temperature|plus (?:extra|more|a little))\b.*)$",
               # "2 onions finely chopped", "2 carrots trimmed and diced", but not "white sliced bread"
               rf"\s+((?:(?:{ADVERBS})\s+)?(?:{PREP})(?=$|\s+(?:and|or|in|into|to|with|on|at|if|then|lengthways|{ADVERBS})\b).*)$"):
        m = re.search(rx, name, re.I)
        if m:
            trailing.insert(0, m.group(1))
            name = name[:m.start()]
    notes = [n.strip() for n in (*trailing, rest, *brackets)]
    return name.strip(" .-"), ", ".join(n for n in notes if n)


def parse(line):
    """One ingredient line -> dict, or None for a blank line. '# Sauce' or 'Sauce:' is a heading."""
    raw = re.sub(r"\s+", " ", line.strip().lstrip("•*-–").strip())
    if not raw:
        return None
    out = {"raw": raw, "heading": False, "qty": None, "qty_max": None, "unit": "", "name": "", "note": ""}
    if raw.startswith("#") or (raw.endswith(":") and not raw[0].isdigit()):
        out.update(raw=raw.strip("#: "), heading=True)
        return out if out["raw"] else None

    m = RE_JUICE.match(raw)
    if m:
        name, note = _split_note(m.group(3))
        out.update(qty=number(m.group(2)) if m.group(2) else 1.0, name=name,
                   note=", ".join(x for x in (m.group(1).lower(), note) if x))
        return out

    # "500g/1lb 2oz beef mince": the metric amount is enough
    text = re.sub(rf"({NUM}\s*(?:g|kg|ml|l|litres?))\s*/\s*(?:[\d½¼¾⅓⅔⅛./-]+\s*(?:fl\s*oz|oz|lb|pints?|cups?)\b\s*)+", r"\1 ", raw, flags=re.I)
    text = re.sub(r"^an?\s+(?=\S)", "1 ", text, flags=re.I)
    text = re.sub(r"^(\d+\s+)?(?:a\s+)?thumb-?\s?size[d]?\s+(?:piece|knob)", lambda m: (m.group(1) or "1 ") + "piece", text, flags=re.I)
    text = re.sub(r"^((?:(?:small|medium|large|big|good|generous)\s+)?(?:handful|pinch|bunch|pack|knob|drizzle|splash|dash)\b)", r"1 \1", text, flags=re.I)
    m = RE_TIMES.match(text) or RE_SIZED.match(text)
    if m and m.group(4).strip():
        out["qty"] = number(m.group(1)) if m.group(1) else 1.0
        out["unit"] = f"{re.sub(r'\s+', '', m.group(2)).lower()} {COUNTS[m.group(3).lower()]}"
        rest = m.group(4)
    else:
        m = RE_QTY.match(text)
        rest = text
        if m and m.group(3).strip():
            out["qty"] = number(m.group(1))
            out["qty_max"] = number(m.group(2)) if m.group(2) else None
            rest = re.sub(r"^(?:x|×)\s+", "", m.group(3))
            u = RE_UNIT.match(rest)
            if u and u.group(2).strip(" ,"):
                word = u.group(1).lower()
                rest = u.group(2)
                if word in MEASURES:
                    out["unit"], factor = MEASURES[word]
                    out["qty"] *= factor
                    if out["qty_max"]:
                        out["qty_max"] *= factor
                else:
                    out["unit"] = COUNTS[word]
                    p = RE_PAREN_SIZE.match(rest)
                    if p and p.group(2):
                        out["unit"] = f"{p.group(1).replace(' ', '').lower()} {out['unit']}"
                        rest = p.group(2)
    name, out["note"] = _split_note(rest)
    if not out["unit"]:
        g = re.match(r"^(.*garlic)\s+cloves?$", name, re.I)
        if g and out["qty"]:
            name, out["unit"] = g.group(1), "clove"
    out["name"] = name or rest.strip()
    return out


def parse_text(text):
    return [p for p in (parse(line) for line in (text or "").splitlines()) if p]


# --------------------------------------------------------------------------- names

INVARIANT = {"couscous", "hummus", "houmous", "asparagus", "molasses", "swiss", "citrus", "octopus", "haggis", "greens", "oats"}


def singular(word):
    w = word.lower()
    if w in INVARIANT or len(w) < 4 or not w.endswith("s") or w.endswith("ss"):
        return word
    if w in ("leaves", "loaves", "halves", "calves"):
        return word[:-3] + "f"
    if w.endswith("ies") and len(w) > 5:
        return word[:-3] + "y"
    if w.endswith(("toes", "shes", "ches", "xes", "sses")):
        return word[:-2]
    return word[:-1]


def plural(word):
    w = word.lower()
    if w in INVARIANT or w.endswith("s"):
        return word
    if w in ("leaf", "loaf", "half"):
        return word[:-1] + "ves"
    if re.search(r"[^aeiou]y$", w):
        return word[:-1] + "ies"
    if w.endswith(("ato", "sh", "ch", "x")):
        return word + "es"
    return word + "s"


def _last(name, fn):
    head, sep, tail = name.rpartition(" ")
    return head + sep + fn(tail)


def key_of(name):
    """What makes two ingredients the same thing: '2 large onions' and '1 onion' both give 'onion'."""
    n = re.sub(r"[^\w\s%&'-]", " ", name.lower())
    n = re.sub(rf"\b(?:finely|roughly|thinly|freshly|coarsely)\s+\w+\s+", "", n)
    n = re.sub(rf"\b(?:{SIZES})\b", " ", n)
    n = re.sub(r"^\s*(?:grated|melted|softened|beaten)\s+(?=\w)", "", n)
    n = re.sub(r"\s+", " ", n).strip()
    return _last(n, singular) or name.lower().strip()


# --------------------------------------------------------------------------- showing amounts

def _num(x):
    """A friendly number: 1½, 0.75 -> ¾, 2.0 -> 2."""
    whole = math.floor(x + 1e-6)
    frac = x - whole
    best = min([(0, ""), (1, "+")] + [(v, k) for k, v in FRACTIONS.items() if k in "½¼¾⅓⅔"], key=lambda f: abs(f[0] - frac))
    if best[1] == "+":
        return str(whole + 1)
    if whole == 0 and not best[1]:
        return "⅛" if x < 0.2 else "¼"
    return f"{whole or ''}{best[1]}"


def _metric(x, small, big):
    if x >= 1000:
        return f"{x / 1000:.2f}".rstrip("0").rstrip(".") + big
    if x >= 100:
        return f"{round(x / 5) * 5}{small}" if abs(x - round(x)) > 0.01 or x % 5 else f"{x:.0f}{small}"
    if x >= 10:
        return f"{round(x)}{small}"
    return f"{x:.1f}".rstrip("0").rstrip(".") + small


def amount(qty, unit, up=False):
    """'400g', '1½ tbsp', '2 × 400g tins'. up=True rounds things you count up to whole ones, for shopping."""
    if qty is None:
        return ""
    if unit == "g":
        return _metric(qty, "g", "kg")
    if unit == "ml":
        return _metric(qty, "ml", "l")
    if unit == "tsp":
        return f"{_num(qty / 3)} tbsp" if qty >= 6 or abs(qty - 3) < 0.01 or abs(qty - 4.5) < 0.01 else f"{_num(qty)} tsp"
    if up and unit != "cup":
        qty = math.ceil(qty - 0.01)
    n = _num(qty)
    if not unit:
        return n
    word = unit if qty <= 1.01 else _last(unit, plural)
    return f"{n} × {word}" if unit[0].isdigit() else f"{n} {word}"


def scaled(ing, factor=1.0):
    """The line as the cook should read it. Left exactly as typed unless it's being scaled."""
    if ing["heading"] or ing["qty"] is None or abs(factor - 1) < 1e-6:
        return ing["raw"]
    lo, hi = ing["qty"] * factor, (ing["qty_max"] or 0) * factor
    amt = amount(lo, ing["unit"])
    if hi:
        amt = f"{amt} to {amount(hi, ing['unit'])}"
    name = ing["name"]
    if not ing["unit"]:
        was, now = max(ing["qty"], ing["qty_max"] or 0), max(lo, hi)
        if now <= 1.01 < was:
            name = _last(name, singular)
        elif was <= 1.01 < now:
            name = _last(name, plural)
    return f"{amt} {name}" + (f", {ing['note']}" if ing["note"] else "")


# --------------------------------------------------------------------------- shopping

AISLES = ["Fruit & veg", "Meat & fish", "Dairy & eggs", "Bakery", "Tins & jars", "Pasta, rice & grains",
          "Herbs, spices & baking", "Oils & sauces", "Frozen", "Snacks & drinks", "Household", "Other"]

# Checked in order, whole words only, so 'coconut milk' is caught before 'milk'.
_GUESS = [
    ("Frozen", "frozen|ice cream|fish fingers?"),
    ("Tins & jars", "tinned|chopped tomato(?:es)?|plum tomatoes|passata|coconut milk|baked beans?|kidney beans?|black beans?|butter beans?|cannellini beans?|chickpeas?|tuna|sweetcorn|olives?(?! oil)|capers?|gherkins?|peanut butter|jam|marmalade|honey"),
    ("Oils & sauces", "oil|vinegar|soy sauce|fish sauce|oyster sauce|hoisin|sriracha|ketchup|mayonnaise|mayo|mustard|worcestershire sauce|hot sauce|sauce|tomato (?:puree|purée|paste)|curry paste|pesto|tahini|miso|stock|stock cubes?|stock pots?|gravy"),
    ("Herbs, spices & baking", "ground(?! (?:beef|pork|lamb|turkey|chicken|coffee))|dried (?:herbs|mixed herbs|oregano|thyme|basil|sage|rosemary|parsley|mint|dill|fruit|chilli)|powder|paprika|cumin|turmeric|cinnamon|nutmeg|cloves|cardamom|garam masala|oregano|mixed herbs|chilli flakes|bay (?:leaf|leaves)|peppercorns?|black pepper|white pepper|salt|pepper and salt|salt and pepper|seasoning|flour|cornflour|sugar|yeast|baking|bicarbonate|vanilla|cocoa|chocolate chips|raisins|sultanas|almonds?|walnuts?|cashews?|pine nuts|sesame seeds|seeds"),
    ("Pasta, rice & grains", "pasta|spaghetti|penne|fusilli|macaroni|tagliatelle|linguine|lasagne|orzo|gnocchi|noodles?|rice|couscous|quinoa|bulgur|lentils?|oats|cereal|polenta|barley|risotto"),
    ("Bakery", "bread|breadcrumbs|baguette|rolls?|buns?|naans?|naan breads?|pittas?|wraps?|tortillas?|bagels?|loaf|brioche|crumpets?"),
    ("Meat & fish", "chicken|beef|pork|lamb|turkey|duck|mince|steaks?|bacon|pancetta|lardons?|sausages?|chorizo|ham|gammon|salami|pepperoni|salmon|cod|haddock|prawns?|mackerel|fish|seafood|meatballs?|burgers?"),
    ("Dairy & eggs", "milk|butter|cream|crème fraîche|creme fraiche|cheese|cheddar|mozzarella|parmesan|feta|halloumi|ricotta|mascarpone|paneer|yoghurt|yogurt|eggs?|egg yolks?|egg whites?|margarine|pastry"),
    ("Fruit & veg", "onions?|shallots?|leeks?|garlic|ginger|potato(?:es)?|carrots?|parsnips?|celery|peppers?|chill(?:i|y|ies|is|ie)|tomato(?:es)?|cucumber|lettuce|salad|rocket|spinach|kale|cabbage|broccoli|cauliflower|courgettes?|aubergines?|squash|pumpkin|mushrooms?|peas|mangetout|beans?|beansprouts|corn|asparagus|beetroot|radish(?:es)?|swede|turnips?|avocados?|lemons?|limes?|oranges?|apples?|bananas?|pears?|berries|strawberries|blueberries|raspberries|mango(?:es)?|pineapple|grapes|coriander|parsley|basil|mint|thyme|rosemary|sage|dill|chives|lemongrass|pak choi"),
    ("Snacks & drinks", "wine|beer|cider|juice|squash drink|cola|lemonade|tonic|coffee|tea|tea bags?|crisps|biscuits?|chocolate|water"),
    ("Household", "washing|foil|cling ?film|kitchen roll|toilet rolls?|loo rolls?|bin bags?|sponges?|bleach|dishwasher|soap|shampoo|toothpaste|nappies|cat food|dog food"),
]
GUESS = [(a, re.compile(rf"\b(?:{p})\b", re.I)) for a, p in _GUESS]
STAPLES = {"salt", "salt and black pepper", "black pepper", "pepper and salt", "salt and pepper", "salt & pepper", "sea salt", "ground black pepper"}
IGNORE = {"water", "boiling water", "cold water", "warm water", "hot water", "ice", "ice water"}


def guess_aisle(name, unit=""):
    if unit.endswith("tin"):
        return "Tins & jars"
    for aisle, rx in GUESS:
        if rx.search(name):
            return aisle
    return "Other"


def combine(uses):
    """[(ingredient, factor, source)] -> {key: {key, name, unit, amounts: {unit: qty}, sources}}."""
    out = {}
    for ing, factor, source in uses:
        if ing["heading"] or not ing["name"]:
            continue
        key = key_of(ing["name"])
        if key in IGNORE:
            continue
        it = out.setdefault(key, {"key": key, "names": [], "unit": ing["unit"], "amounts": {}, "sources": []})
        it["names"].append(ing["name"])
        if ing["qty"] is not None:
            q = (ing["qty_max"] or ing["qty"]) * factor
            it["amounts"][ing["unit"]] = it["amounts"].get(ing["unit"], 0) + q
        if source not in it["sources"]:
            it["sources"].append(source)
    for it in out.values():
        count = it["amounts"].get("")
        name = it.pop("names")[0]
        if count is not None:
            name = _last(name, plural if count > 1.01 else singular)
        it["name"] = name
        it["amount"] = " + ".join(amount(q, u, up=True) for u, q in it["amounts"].items())
    return out
