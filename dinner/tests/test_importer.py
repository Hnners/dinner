import asyncio
import json

import pytest

from app import db, importer, main
from app import ingredients as ing
from tests.test_dinner import c, recipe  # noqa: F401

# Laid out the way the big recipe sites do it, with made-up words.
RECIPE = {
    "@context": "https://schema.org", "@type": "Recipe", "name": "Henry&#039;s test ragu", "description": "<p>A slow one.</p>",
    "image": [{"@type": "ImageObject", "url": "https://img.example.com/ragu.jpg?w=440&amp;h=400", "width": 440}],
    "recipeYield": 6, "prepTime": "PT25M", "cookTime": "PT1H50M", "totalTime": "PT2H15M", "keywords": "Batch cook, Beef",
    "recipeIngredient": ["1 tbsp olive oil", "2 medium onions finely chopped", "2 carrots trimmed and finely chopped",
                         "2 x 400g tins plum tomatoes", "75g parmesan grated, plus extra to serve"],
    "recipeInstructions": [
        {"@type": "HowToStep", "text": "<p>Soften the onions &amp; carrots.</p>"},
        {"@type": "HowToSection", "name": "To finish", "itemListElement": [{"@type": "HowToStep", "text": "Add the tomatoes."}, {"@type": "HowToStep", "text": "Simmer."}]}],
}


def page(*blocks, head=""):
    return "<html><head>" + head + "".join(f'<script type="application/ld+json">{b if isinstance(b, str) else json.dumps(b)}</script>' for b in blocks) + "</head></html>"


def test_reads_a_recipe_page():
    r = importer.read_page(page({"@type": "WebSite", "name": "x"}, RECIPE), "https://example.com/ragu")
    assert (r["name"], r["description"], r["servings"], r["prep_min"], r["cook_min"]) == ("Henry's test ragu", "A slow one.", 6, 25, 110)
    assert r["photo_url"] == "https://img.example.com/ragu.jpg?w=440&h=400"
    assert r["steps"].splitlines() == ["Soften the onions & carrots.", "To finish: Add the tomatoes.", "Simmer."]
    assert [p["name"] for p in ing.parse_text(r["ingredients"])] == ["olive oil", "medium onions", "carrots", "plum tomatoes", "parmesan"]


@pytest.mark.parametrize("wrap", [
    lambda r: {"@graph": [{"@type": "WebPage"}, r]},
    lambda r: [r],
    lambda r: {**r, "@type": ["Recipe", "NewsArticle"]},
    lambda r: {"@type": "WebPage", "mainEntity": r},
    lambda r: {**r, "@type": "http://schema.org/Recipe"},
])
def test_finds_the_recipe_wherever_it_is(wrap):
    assert importer.read_page(page(wrap(RECIPE)), "https://e.com")["servings"] == 6


def test_messy_pages():
    r = importer.read_page(page("{not json", {"@type": "Recipe", "name": "Soup", "recipeYield": ["Serves 4", "4 bowls"], "totalTime": "PT40M",
        "recipeIngredient": "1 leek\n200g peas", "recipeInstructions": "<ol><li>Chop.</li><li>Boil.</li></ol>", "image": None},
        head='<meta property="og:image" content="/soup.jpg">'), "https://e.com/a/b")
    assert (r["servings"], r["cook_min"], r["ingredients"], r["steps"]) == (4, 40, "1 leek\n200g peas", "Chop.\nBoil.")
    assert r["photo_url"] == "https://e.com/soup.jpg"
    # raw line breaks inside JSON strings are invalid but common
    assert importer.read_page(page('{"@type":"Recipe","name":"X","recipeInstructions":"Mix.\nBake."}'), "https://e.com")["steps"] == "Mix.\nBake."


@pytest.mark.parametrize("html", ["", "<html>", page(), page([]), page("null"), page({"@type": "Recipe", "name": "Empty"}), page({"@type": "Article"})])
def test_no_recipe(html):
    with pytest.raises(importer.ImportFailed):
        importer.read_page(html, "https://e.com")


@pytest.mark.parametrize("v,want", [("PT1H30M", 90), ("PT90M", 90), ("P0DT0H25M", 25), ("PT45M0S", 45), ("1 hr and 35 mins", 95), ("45 minutes", 45), ("", 0), (None, 0), ("P", 0), ("soon", 0)])
def test_minutes(v, want):
    assert importer.minutes(v) == want


PASTED = """Veg chilli
Save
A warming pot that is better the next day, and freezes well too.
Preparation and cooking time
Prep:15 mins
Cook:1 hr and 10 mins
Easy
Serves 4
Ingredients
• 2 onions, chopped
• 2 x 400g tins kidney beans
For the topping
50g cheddar
Method
STEP 1
Fry the onions.
STEP 2
Add the beans and simmer for 1 hour.
Recipe tips
Freeze in portions.
Comments (12)
Lovely!
"""


def test_pasted_text():
    r = importer.read_text(PASTED)
    assert (r["name"], r["servings"], r["prep_min"], r["cook_min"]) == ("Veg chilli", 4, 15, 70)
    assert r["description"].startswith("A warming pot")
    assert r["ingredients"].splitlines() == ["2 onions, chopped", "2 x 400g tins kidney beans", "# For the topping", "50g cheddar"]
    assert r["steps"].splitlines() == ["Fry the onions.", "Add the beans and simmer for 1 hour."]
    assert r["notes"] == "Freeze in portions."


def test_pasted_without_headings():
    r = importer.read_text("Pancakes\nServes 2\n100g flour\n2 eggs\n300ml milk\nsalt\nWhisk it all together.\nFry for 1 minute each side.")
    assert r["ingredients"].splitlines() == ["100g flour", "2 eggs", "300ml milk", "salt"]
    assert r["steps"].splitlines() == ["Whisk it all together.", "Fry for 1 minute each side."]
    with pytest.raises(importer.ImportFailed):
        importer.read_text("just some words")


@pytest.mark.parametrize("url", ["http://127.0.0.1/", "http://localhost:8123/", "http://192.168.1.1/", "http://10.0.0.1", "http://172.30.32.1/",
                                 "http://169.254.169.254/", "http://[::1]/", "http://[::ffff:127.0.0.1]/", "file:///etc/passwd", "ftp://e.com", "http://", "http://0.0.0.0", "http://2130706433/"])
def test_home_network_is_off_limits(url):
    with pytest.raises(importer.ImportFailed):
        asyncio.run(importer.fetch(url, 1000))


def test_import_endpoint(c, monkeypatch):
    a = recipe(c, "Old ragu", "", source="http://www.example.com/ragu/", tags=["Beef", "Quick"])
    seen = []

    async def fake(url, limit):
        seen.append(url)
        return "https://example.com/ragu?utm=1", "text/html; charset=utf-8", page(RECIPE).encode()
    monkeypatch.setattr(importer, "fetch", fake)
    r = c.post("/api/import", json={"url": "Look at this! https://example.com/r"}).json()
    assert seen == ["https://example.com/r"] and r["existing"]["id"] == a and r["tags"] == ["Beef"]
    assert len(c.get("/api/recipes").json()) == 1  # nothing saved
    assert c.post("/api/import", json={"url": "example.com/r"}).status_code == 200
    assert c.post("/api/import", json={"url": "pie"}).status_code == 422
    assert c.post("/api/import", json={}).status_code == 422
    assert c.post("/api/import", json={"text": PASTED, "url": "https://x.com"}).json()["source"] == "https://x.com"


@pytest.mark.parametrize("line,name,note", [
    ("2 carrots trimmed and finely chopped", "carrots", "trimmed and finely chopped"),
    ("75g parmesan grated, plus extra to serve", "parmesan", "grated, plus extra to serve"),
    ("1 red chilli deseeded and chopped (optional)", "red chilli", "deseeded and chopped, optional"),
    ("6 slices white sliced bread", "white sliced bread", ""),
    ("500g/1lb 2oz beef mince", "beef mince", ""),
    ("500g (1lb 2oz) beef mince", "beef mince", "1lb 2oz"),
])
def test_website_style_ingredients(line, name, note):
    p = ing.parse(line)
    assert (p["name"], p["note"]) == (name, note)


@pytest.mark.parametrize("category,want", [("Dinner, Main course", ["Meal"]), ("Dessert", ["Dessert"]), ("Side dish", ["Side"]),
                                           ("Afternoon tea, Snack", ["Snack"]), ("Cakes and baking", ["Baking"]), ("", [])])
def test_types_from_the_site(category, want):
    assert importer.guess_types(category) == want


def test_import_sets_type_once(c, monkeypatch):
    recipe(c, "Pie", "", tags=["dessert"])

    async def fake(url, limit):
        return url, "text/html", page({**RECIPE, "recipeCategory": ["Dessert"], "keywords": "dessert"}).encode()
    monkeypatch.setattr(importer, "fetch", fake)
    assert c.post("/api/import", json={"url": "https://e.com/x"}).json()["tags"] == ["Dessert"]


@pytest.mark.parametrize("n,want", [
    ({"@type": "NutritionInformation", "calories": "624 calories", "fatContent": "25 grams fat", "saturatedFatContent": "10 grams", "carbohydrateContent": "58 grams carbohydrates", "proteinContent": "35 grams protein"}, (624, 35, 58, 25)),
    ({"calories": "2,611 kJ"}, (624, None, None, None)),
    ({"calories": "2611 kJ / 1,024 kcal", "proteinContent": "7.5g"}, (1024, 7.5, None, None)),
    ({"calories": 300, "fatContent": ""}, (300, None, None, None)),
    ([], (None,) * 4), (None, (None,) * 4), ("lots", (None,) * 4),
])
def test_nutrition_from_a_page(n, want):
    r = importer.read_page(page({**RECIPE, "nutrition": n}), "https://e.com")
    assert (r["kcal"], r["protein"], r["carbs"], r["fat"]) == want


@pytest.mark.parametrize("block", [
    "kcal 431\nfat 6.5g\nsaturates 2g\ncarbs 70g\nsugars 15g\nprotein 30g",
    "kcal\n431\nfat\n6.5g\nsaturates\n2g\ncarbs\n70g\nprotein\n30g",
    "1,803kJ / 431kcal\n30g protein\n70g carbohydrate, of which 15g sugars\n6.5g fat, of which 2g saturates",
    "431 calories, 30g protein, 70g carbs, 6.5g fat",
])
def test_nutrition_from_pasted_text(block):
    r = importer.read_text(f"Stew\nServes 2\nNutrition: per serving\n{block}\nIngredients\n200g low fat yoghurt\n50g protein powder\nMethod\nMix.")
    assert (r["kcal"], r["protein"], r["carbs"], r["fat"]) == (431, 30, 70, 6.5)
    assert r["ingredients"].splitlines() == ["200g low fat yoghurt", "50g protein powder"]
