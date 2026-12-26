import json

import pytest

from app import importer, tiktok
from tests.test_dinner import c  # noqa: F401

VIDEO = "https://www.tiktok.com/@somecook/video/7000000000000000001"
# Laid out like a real one: parts run into their ingredients, and there's hardly any punctuation
CAPTION = """Crispy tofu bites.
Ingredients
1 block tofu
For the coating: 1 1/2 cup corn starch 2 tsp garlic powder Salt to taste 1 tsp paprika
For the sticky sauce
1/3 cup honey 2 tbsp soy sauce 3 cloves garlic, minced 1 tbsp butter, cold
Method: Press the tofu. Toss it in the coating and fry for 4–6 minutes. For the sauce, simmer the honey. Pour it over.
#tofu #Quick"""


def page(desc=CAPTION, vid="7000000000000000001", **item):
    data = {"__DEFAULT_SCOPE__": {"webapp.video-detail": {"itemInfo": {"itemStruct": {
        "id": vid, "desc": desc, "author": {"nickname": "Some Cook", "uniqueId": "somecook"},
        "video": {"cover": "https://p16.example.com/c.jpg?x=1&y=2"}, **item}}}}}
    return f'<html><script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">{json.dumps(data)}</script></html>'


@pytest.mark.parametrize("caption", [CAPTION, " ".join(CAPTION.split())])
def test_splits_a_real_style_of_caption(caption):
    r = tiktok.read_caption(caption)
    assert r["name"] == "Crispy tofu bites"
    assert r["ingredients"].splitlines() == [
        "1 block tofu", "# For the coating", "1 1/2 cup corn starch", "2 tsp garlic powder", "Salt to taste", "1 tsp paprika",
        "# For the sticky sauce", "1/3 cup honey", "2 tbsp soy sauce",
        "3 cloves garlic, minced", "1 tbsp butter, cold"]
    assert r["steps"].splitlines() == ["Press the tofu.", "Toss it in the coating and fry for 4–6 minutes.", "For the sauce, simmer the honey.", "Pour it over."]


@pytest.mark.parametrize("caption,name,ings,steps", [
    ("Creamy pasta 🍝🔥 Ingredients: 500g chicken 2 tbsp oil salt & pepper 200ml cream Method: 1. Fry the chicken. 2. Add the cream. Enjoy! #fyp",
     "Creamy pasta", ["500g chicken", "2 tbsp oil", "salt & pepper", "200ml cream"], ["Fry the chicken.", "Add the cream."]),
    ("Best sticky chicken 😍 🍗 8 chicken thighs 🍯 3 tbsp honey 🧄 4 garlic cloves Mix everything then bake at 200c for 35 minutes.",
     "Best sticky chicken", ["8 chicken thighs", "3 tbsp honey", "4 garlic cloves"], ["Mix everything then bake at 200c for 35 minutes."]),
    ("Beans\n\nIngredients:\n- 2 x 400g tins beans, drained\n- 1 onion, chopped\n\nInstructions:\n1. Cook it.", "Beans",
     ["2 x 400g tins beans, drained", "1 onion, chopped"], ["Cook it."]),
    ("3 ingredient flapjacks 200g butter 200g golden syrup 400g oats", "3 ingredient flapjacks", ["200g butter", "200g golden syrup", "400g oats"], []),
    ("5 minute lunch! 1. Toast the bread 2. Smash an avocado", "5 minute lunch", [], ["Toast the bread", "Smash an avocado"]),
    ("wait for it 😂 #dinner", "wait for it", [], []),
    ("", "", [], []), ("#fyp #food", "", [], []), ("🔥" * 50, "", [], []),
])
def test_captions(caption, name, ings, steps):
    r = tiktok.read_caption(caption)
    assert (r["name"], r["ingredients"].splitlines(), r["steps"].splitlines()) == (name, ings, steps)
    assert r["warning"]


def test_macros_arent_groceries():
    r = tiktok.read_caption("Burrito bowl\n520 kcal | 45g protein | 50g carbs | 14g fat\nServes 4\nIngredients:\n- 600g chicken\n- 30g protein powder\nMethod:\n1. Cook it.")
    assert (r["kcal"], r["protein"], r["carbs"], r["fat"], r["servings"]) == (520, 45, 50, 14, 4)
    assert r["ingredients"].splitlines() == ["600g chicken", "30g protein powder"]


def test_reads_the_page():
    assert tiktok.read_page(page(), VIDEO) == (CAPTION, "Some Cook", "https://p16.example.com/c.jpg?x=1&y=2")
    paras = page(desc="One two", contents=[{"desc": "One"}, {"desc": "two"}])
    assert tiktok.read_page(paras, VIDEO)[0] == "One\ntwo"
    assert tiktok.read_page(page(vid="999"), VIDEO)[0] == ""  # another video's caption is no use
    tag = '<meta property="og:description" content="12 Likes. TikTok video from A (@a): “Soup: 1 leek”. original sound">'
    assert tiktok.read_page(tag, VIDEO)[0] == "Soup: 1 leek"
    for junk in ("", "<html>", '<script id="x" type="application/json">{bad</script>'):
        assert tiktok.read_page(junk, VIDEO) == ("", "", "")


def test_import_endpoint(c, monkeypatch):
    async def follow(url):
        return VIDEO

    async def fetch(url, limit):
        return url, "text/html", page().encode()
    monkeypatch.setattr(tiktok, "_follow", follow)
    monkeypatch.setattr(importer, "fetch", fetch)
    r = c.post("/api/import", json={"url": "https://vm.tiktok.com/ABC/"}).json()
    assert (r["source"], r["description"], r["photo_url"][:12]) == (VIDEO, "From Some Cook on TikTok", "https://p16.") and "1 block tofu" in r["ingredients"]

    async def refused(url, limit):
        raise importer.ImportFailed("no")
    monkeypatch.setattr(importer, "fetch", refused)
    r = c.post("/api/import", json={"url": VIDEO}).json()
    assert r["source"] == VIDEO and "wouldn't hand over" in r["warning"] and r["servings"] == 2


@pytest.mark.parametrize("url,yes", [("https://vm.tiktok.com/x", True), ("https://www.tiktok.com/@a/video/1", True), ("https://nottiktok.com/", False), ("https://tiktok.com.evil.com/", False)])
def test_only_tiktok(url, yes):
    assert tiktok.is_tiktok(url) is yes


def test_video_address():
    assert tiktok._video(VIDEO + "?_r=1&_t=abc") == VIDEO
    assert tiktok._video("https://www.tiktok.com/@somecook") is None
