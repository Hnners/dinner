"""D.I.N.N.E.R. — Dishes, Ingredients, Nightly Nosh & Easy Recipes. Home Assistant add-on backend."""
import asyncio
import hashlib
import io
import json
import logging
import os
import random
import re
import uuid
from contextlib import asynccontextmanager
from datetime import date, timedelta
from typing import List, Literal, Optional

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image, ImageOps, UnidentifiedImageError
from pydantic import BaseModel, Field

from . import db, ha, importer, nutrition, tiktok
from . import ingredients as ing

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("dinner")

VERSION = "0.8.0"
HERE = os.path.dirname(__file__)


def _assets_fingerprint():
    """A short hash of the page's script and styles, put on their URLs so a browser
    fetches them again whenever they change, whatever the version number says."""
    digest = hashlib.sha1()
    for name in ("style.css", "app.js"):
        with open(os.path.join(HERE, "static", name), "rb") as f:
            digest.update(f.read())
    return digest.hexdigest()[:10]


ASSETS = _assets_fingerprint()
OPTIONS_PATH = os.path.join(db.DATA_DIR, "options.json")
DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
# Ready-made tags, offered as buttons. Stored as ordinary tags.
TYPES = ["Meal", "Dessert", "Snack", "Breakfast", "Side", "Baking", "Drink"]
SLOTS = ["breakfast", "lunch", "dinner", "snack"]
SLOT_ORDER = "CASE p.slot WHEN 'breakfast' THEN 0 WHEN 'lunch' THEN 1 WHEN 'dinner' THEN 2 ELSE 3 END"
DEFAULTS = {"week_starts": "monday", "default_servings": 2, "publish_sensors": True, "show_nutrition": True,
            "max_upload_mb": 25, "photo_max_px": 2048}


def options():
    o = dict(DEFAULTS)
    try:
        with open(OPTIONS_PATH) as f:
            o.update({k: v for k, v in json.load(f).items() if v is not None})
    except (OSError, ValueError):
        pass
    return o


def week_of(d: date) -> date:
    """The first day of the week that d falls in."""
    first = DAYS.index(options()["week_starts"])
    return d - timedelta(days=(d.weekday() - first) % 7)


changed = asyncio.Event()  # set after anything is saved, so the sensors update straight away


@asynccontextmanager
async def lifespan(_app):
    db.init()
    task = asyncio.create_task(sensor_loop())
    log.info("D.I.N.N.E.R. %s started (HA API %s)", VERSION, "connected" if ha.available() else "not available")
    yield
    task.cancel()


app = FastAPI(title="D.I.N.N.E.R.", version=VERSION, docs_url=None, redoc_url=None, lifespan=lifespan)


@app.middleware("http")
async def note_changes(request: Request, call_next):
    response = await call_next(request)
    if request.method != "GET" and response.status_code < 400:
        changed.set()
    return response


def user_of(request: Request):
    return (request.headers.get("X-Remote-User-Display-Name")
            or request.headers.get("X-Remote-User-Name") or "")


def clean(s):
    return re.sub(r"\s+", " ", s or "").strip()


def need(obj, what="Not found"):
    if not obj:
        raise HTTPException(404, what)
    return obj


# --------------------------------------------------------------------------- meta

@app.get("/api/meta")
async def meta(request: Request):
    with db.connect() as con:
        tags = [t["name"] for t in db.rows(con, """SELECT DISTINCT t.name FROM tags t
            JOIN recipe_tags x ON x.tag_id = t.id ORDER BY t.name COLLATE NOCASE""")]
        n = db.row(con, "SELECT COUNT(*) AS n FROM recipes")["n"]
    today = date.today()
    return {"version": VERSION, "user": user_of(request), "tags": tags, "types": TYPES, "recipes": n, "nutrition": options()["show_nutrition"], "aisles": ing.AISLES,
            "today": today.isoformat(), "week": week_of(today).isoformat(),
            "default_servings": options()["default_servings"]}


# --------------------------------------------------------------------------- recipes

class RecipeIn(BaseModel):
    name: str
    description: str = ""
    servings: int = Field(2, ge=1, le=100)
    prep_min: int = Field(0, ge=0, le=10000)
    cook_min: int = Field(0, ge=0, le=10000)
    ingredients: str = ""
    steps: str = ""
    notes: str = ""
    source: str = ""
    tags: List[str] = []
    # per serving
    kcal: Optional[float] = Field(None, ge=0, le=10000)
    protein: Optional[float] = Field(None, ge=0, le=10000)
    carbs: Optional[float] = Field(None, ge=0, le=10000)
    fat: Optional[float] = Field(None, ge=0, le=10000)


def decorate(con, recipes):
    """Add the tags and photos to a list of recipes."""
    tags, photos = {}, {}
    for t in con.execute("""SELECT x.recipe_id, t.name FROM recipe_tags x JOIN tags t ON t.id = x.tag_id
                            ORDER BY t.name COLLATE NOCASE"""):
        tags.setdefault(t["recipe_id"], []).append(t["name"])
    for p in con.execute("SELECT recipe_id, id FROM photos ORDER BY id"):
        photos.setdefault(p["recipe_id"], []).append(p["id"])
    for r in recipes:
        r["tags"] = tags.get(r["id"], [])
        r["photos"] = photos.get(r["id"], [])
        r["photo"] = r["photos"][0] if r["photos"] else None
        r["total_min"] = r["prep_min"] + r["cook_min"]
    return recipes


def method_of(r):
    """The steps, without any numbers typed in front of them."""
    return [re.sub(r"^\s*(?:step\s*)?\d+[.):]\s*", "", s, flags=re.I).strip() for s in r["steps"].splitlines() if s.strip()]


def food_fixes(con):
    return {f["key"]: f for f in db.rows(con, "SELECT * FROM food_match")}


def estimate(con, recipes):
    """Fill in estimated nutrition for recipes that don't have their own figures."""
    if options()["show_nutrition"]:
        fixes = json.dumps(food_fixes(con), sort_keys=True)
        for r in recipes:
            nutrition.fill_in(r, fixes)


def set_tags(con, recipe_id, names):
    con.execute("DELETE FROM recipe_tags WHERE recipe_id=?", (recipe_id,))
    for n in names:
        n = clean(n)[:40]
        if n:
            con.execute("INSERT INTO tags(name) VALUES(?) ON CONFLICT(name) DO NOTHING", (n,))
            con.execute("INSERT OR IGNORE INTO recipe_tags(recipe_id, tag_id) SELECT ?, id FROM tags WHERE name=?", (recipe_id, n))


@app.get("/api/recipes")
async def list_recipes():
    """Every recipe, without the method. The page searches and filters this itself."""
    with db.connect() as con:
        recipes = decorate(con, db.rows(con, """
            SELECT id, name, description, servings, prep_min, cook_min, favourite, ingredients, source,
              kcal, protein, carbs, fat,
              (SELECT MAX(date) FROM plan WHERE recipe_id = r.id AND date <= ?) AS last_had
            FROM recipes r ORDER BY name COLLATE NOCASE""", (date.today().isoformat(),)))
        estimate(con, recipes)
    return recipes


def _values(body: RecipeIn):
    name = clean(body.name)
    if not name:
        raise HTTPException(400, "Give the recipe a name")
    return (name, body.description.strip(), body.servings, body.prep_min, body.cook_min,
            body.ingredients.strip(), body.steps.strip(), body.notes.strip(), body.source.strip(),
            body.kcal, body.protein, body.carbs, body.fat)


@app.post("/api/recipes")
async def create_recipe(body: RecipeIn, request: Request):
    values = _values(body)
    with db.connect() as con:
        rid = con.execute("""INSERT INTO recipes(name, description, servings, prep_min, cook_min, ingredients, steps,
            notes, source, kcal, protein, carbs, fat, created_by) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (*values, user_of(request))).lastrowid
        set_tags(con, rid, body.tags)
    return {"id": rid}


@app.get("/api/recipes/{recipe_id}")
async def get_recipe(recipe_id: int, servings: Optional[int] = None):
    with db.connect() as con:
        r = need(db.row(con, "SELECT * FROM recipes WHERE id=?", (recipe_id,)), "Recipe not found")
        decorate(con, [r])
        estimate(con, [r])
        r["working"] = nutrition.work_out(r["ingredients"], r["servings"], food_fixes(con))[1] if r.get("estimated") or (
            options()["show_nutrition"] and r["kcal"] is None) else []
        r["planned"] = db.rows(con, "SELECT date, slot FROM plan WHERE recipe_id=? AND date>=? ORDER BY date LIMIT 5",
                               (recipe_id, date.today().isoformat()))
    r["for"] = min(max(servings or r["servings"], 1), 100)
    factor = r["for"] / r["servings"]
    r["lines"] = [{"heading": p["heading"], "text": ing.scaled(p, factor)} for p in ing.parse_text(r["ingredients"])]
    r["method"] = method_of(r)
    return r


@app.put("/api/recipes/{recipe_id}")
async def update_recipe(recipe_id: int, body: RecipeIn):
    values = _values(body)
    with db.connect() as con:
        need(db.row(con, "SELECT id FROM recipes WHERE id=?", (recipe_id,)), "Recipe not found")
        con.execute("""UPDATE recipes SET name=?, description=?, servings=?, prep_min=?, cook_min=?, ingredients=?,
            steps=?, notes=?, source=?, kcal=?, protein=?, carbs=?, fat=?, updated_at=datetime('now') WHERE id=?""", (*values, recipe_id))
        set_tags(con, recipe_id, body.tags)
    return {"ok": True}


# --------------------------------------------------------------------------- foods, for estimating nutrition

@app.get("/api/foods")
async def list_foods():
    return [{"name": f["name"], "kcal": f["kcal"], "each": f["grams"].get("each"), "search": ", ".join(f["names"])}
            for f in nutrition.FOODS.values()]


class FoodFixIn(BaseModel):
    key: str
    kind: Literal["auto", "food", "own", "skip"]
    food: Optional[str] = None
    each: Optional[float] = Field(None, gt=0, le=20000)
    kcal: Optional[float] = Field(None, ge=0, le=1000)
    protein: Optional[float] = Field(None, ge=0, le=100)
    carbs: Optional[float] = Field(None, ge=0, le=100)
    fat: Optional[float] = Field(None, ge=0, le=100)


@app.get("/api/food-match")
async def get_food_match(key: str):
    with db.connect() as con:
        return db.row(con, "SELECT * FROM food_match WHERE key=?", (key,)) or {"key": key, "kind": "auto"}


@app.put("/api/food-match")
async def set_food_match(body: FoodFixIn):
    """Correct how an ingredient is counted, in every recipe that uses it."""
    if body.kind == "food" and body.food not in nutrition.FOODS:
        raise HTTPException(400, "Choose a food from the list")
    if body.kind == "own" and body.kcal is None:
        raise HTTPException(400, "Fill in at least the calories per 100g")
    with db.connect() as con:
        con.execute("DELETE FROM food_match WHERE key=?", (body.key,))
        if body.kind != "auto":
            con.execute("INSERT INTO food_match(key, kind, food, each, kcal, protein, carbs, fat) VALUES(?,?,?,?,?,?,?,?)",
                        (body.key, body.kind, body.food, body.each, body.kcal, body.protein, body.carbs, body.fat))
    return {"ok": True}


class FavouriteIn(BaseModel):
    favourite: bool


@app.put("/api/recipes/{recipe_id}/favourite")
async def set_favourite(recipe_id: int, body: FavouriteIn):
    with db.connect() as con:
        con.execute("UPDATE recipes SET favourite=? WHERE id=?", (int(body.favourite), recipe_id))
    return {"ok": True}


@app.delete("/api/recipes/{recipe_id}")
async def delete_recipe(recipe_id: int):
    """Days it was planned for keep its name."""
    with db.connect() as con:
        r = need(db.row(con, "SELECT name FROM recipes WHERE id=?", (recipe_id,)), "Recipe not found")
        photos = db.rows(con, "SELECT * FROM photos WHERE recipe_id=?", (recipe_id,))
        con.execute("UPDATE plan SET title=? WHERE recipe_id=?", (r["name"], recipe_id))
        con.execute("DELETE FROM recipes WHERE id=?", (recipe_id,))
    for p in photos:
        _remove_files(p)
    return {"ok": True}


class ParseIn(BaseModel):
    text: str = ""


@app.post("/api/parse")
async def parse_preview(body: ParseIn):
    """How the ingredients box will be understood, shown while you type."""
    out = []
    for p in ing.parse_text(body.text):
        out.append({"heading": p["heading"], "name": p["name"] or p["raw"], "note": p["note"],
                    "amount": ing.amount(p["qty_max"] or p["qty"], p["unit"]),
                    "aisle": "" if p["heading"] else ing.guess_aisle(p["name"], p["unit"])})
    return out


# --------------------------------------------------------------------------- importing

class ImportIn(BaseModel):
    url: str = ""
    text: str = ""


def _same_page(a, b):
    def norm(u):
        return re.sub(r"^https?://(?:www\.)?|[?#].*$|/+$", "", u.strip().lower())
    return bool(norm(a)) and norm(a) == norm(b)


@app.post("/api/import")
async def import_recipe(body: ImportIn):
    """Read a recipe from a link or pasted text and hand it back to be checked. Nothing is saved here."""
    try:
        if body.text.strip():
            r = importer.read_text(body.text[:100_000])
            r["source"] = body.url.strip()
        else:
            # People share "Look at this https://..." as often as a bare link
            m = re.search(r"https?://\S+", body.url)
            url = m.group() if m else f"https://{body.url.strip()}" if re.fullmatch(r"[\w-]+(\.[\w-]+)+(/\S*)?", body.url.strip()) else ""
            if not url:
                raise importer.ImportFailed("Paste a web link, starting with https://")
            if tiktok.is_tiktok(url):
                r = await tiktok.fetch(url)
            else:
                final, kind, raw = await importer.fetch(url, 8 * 1024 * 1024)
                r = await asyncio.to_thread(importer.read_page, importer.decode(raw, kind), final)
    except importer.ImportFailed as e:
        raise HTTPException(422, str(e))
    words, category = r.pop("words"), r.pop("category", "")
    with db.connect() as con:
        tags = [t["name"] for t in db.rows(con, "SELECT DISTINCT t.name FROM tags t JOIN recipe_tags x ON x.tag_id = t.id")]
        r["tags"] = importer.guess_types(category)
        r["tags"] += [t for t in tags if t.lower() in words and t.lower() not in {x.lower() for x in r["tags"]}]
        r["existing"] = next((x for x in db.rows(con, "SELECT id, name, source FROM recipes") if _same_page(x["source"], r["source"])), None)
    r["servings"] = r["servings"] or options()["default_servings"]
    return r


# --------------------------------------------------------------------------- photos

def _save_image(raw: bytes):
    """Resize, fix rotation, save a JPEG and a thumbnail. Returns (stored_name, thumb_name)."""
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(raw)))
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
        raise HTTPException(400, "That file isn't a photo D.I.N.N.E.R. can read (use JPEG, PNG or WebP)")
    if img.mode != "RGB":
        img = img.convert("RGB")
    stem = uuid.uuid4().hex
    max_px = int(options()["photo_max_px"])
    thumb = ImageOps.fit(img, (640, 400))
    img.thumbnail((max_px, max_px))
    img.save(os.path.join(db.PHOTOS_DIR, stem + ".jpg"), "JPEG", quality=85)
    thumb.save(os.path.join(db.PHOTOS_DIR, stem + "_t.jpg"), "JPEG", quality=80)
    return stem + ".jpg", stem + "_t.jpg"


def _remove_files(p):
    for n in (p["stored_name"], p["thumb_name"]):
        try:
            os.remove(os.path.join(db.PHOTOS_DIR, n))
        except OSError:
            pass


@app.post("/api/recipes/{recipe_id}/photos")
async def upload_photos(recipe_id: int, files: List[UploadFile] = File(...)):
    limit = int(options()["max_upload_mb"])
    with db.connect() as con:
        need(db.row(con, "SELECT id FROM recipes WHERE id=?", (recipe_id,)), "Recipe not found")
    made = []
    for f in files:
        raw = await f.read()
        if len(raw) > limit * 1024 * 1024:
            raise HTTPException(413, f"{f.filename} is bigger than {limit} MB")
        stored, thumb = await asyncio.to_thread(_save_image, raw)
        with db.connect() as con:
            made.append(con.execute("INSERT INTO photos(recipe_id, stored_name, thumb_name) VALUES(?,?,?)",
                                    (recipe_id, stored, thumb)).lastrowid)
    return {"ids": made}


class PhotoUrlIn(BaseModel):
    url: str


@app.post("/api/recipes/{recipe_id}/photo-from-web")
async def photo_from_web(recipe_id: int, body: PhotoUrlIn):
    """Keep our own copy of an imported recipe's photo."""
    with db.connect() as con:
        need(db.row(con, "SELECT id FROM recipes WHERE id=?", (recipe_id,)), "Recipe not found")
    try:
        _, _, raw = await importer.fetch(body.url, int(options()["max_upload_mb"]) * 1024 * 1024)
    except importer.ImportFailed:
        raise HTTPException(422, "The website wouldn't hand over the photo")
    stored, thumb = await asyncio.to_thread(_save_image, raw)
    with db.connect() as con:
        return {"id": con.execute("INSERT INTO photos(recipe_id, stored_name, thumb_name) VALUES(?,?,?)",
                                  (recipe_id, stored, thumb)).lastrowid}


@app.get("/api/photos/{photo_id}")
async def get_photo(photo_id: int, thumb: bool = False):
    with db.connect() as con:
        p = need(db.row(con, "SELECT * FROM photos WHERE id=?", (photo_id,)), "Photo not found")
    path = os.path.join(db.PHOTOS_DIR, p["thumb_name"] if thumb else p["stored_name"])
    if not os.path.exists(path):
        raise HTTPException(404, "Photo file missing")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=31536000, immutable"})


@app.delete("/api/photos/{photo_id}")
async def delete_photo(photo_id: int):
    with db.connect() as con:
        p = need(db.row(con, "SELECT * FROM photos WHERE id=?", (photo_id,)), "Photo not found")
        con.execute("DELETE FROM photos WHERE id=?", (photo_id,))
    _remove_files(p)
    return {"ok": True}


# --------------------------------------------------------------------------- meal plan

class PlanIn(BaseModel):
    date: date
    slot: Literal["breakfast", "lunch", "dinner", "snack"] = "dinner"
    recipe_id: Optional[int] = None
    title: str = ""
    servings: int = Field(2, ge=1, le=100)
    note: str = ""


def plan_between(con, start: date, end: date):
    entries = db.rows(con, f"""
        SELECT p.*, COALESCE(r.name, p.title) AS name, r.prep_min + r.cook_min AS total_min,
               r.kcal, r.protein, r.carbs, r.fat, r.ingredients, r.servings AS recipe_servings,
               (SELECT MIN(id) FROM photos WHERE recipe_id = r.id) AS photo
        FROM plan p LEFT JOIN recipes r ON r.id = p.recipe_id
        WHERE p.date BETWEEN ? AND ? ORDER BY p.date, {SLOT_ORDER}, p.id""", (start.isoformat(), end.isoformat()))
    counted = [{**e, "servings": e["recipe_servings"]} for e in entries if e["recipe_id"]]
    estimate(con, counted)
    found = {e["id"]: e for e in counted}
    for e in entries:
        r = found.get(e["id"], {})
        e.update({k: r.get(k) for k in nutrition.MACROS}, estimated=r.get("estimated", False), missing=r.get("missing", []))
        del e["ingredients"], e["recipe_servings"]
    return entries


@app.get("/api/plan")
async def get_plan(week: Optional[date] = None):
    start = week_of(week or date.today())
    with db.connect() as con:
        entries = plan_between(con, start, start + timedelta(days=6))
    days = [(start + timedelta(days=i)).isoformat() for i in range(7)]
    return {"week": days[0], "days": [{"date": d, "entries": [e for e in entries if e["date"] == d]} for d in days]}


def _plan_values(con, body: PlanIn):
    title = clean(body.title)[:120]
    if body.recipe_id:
        need(db.row(con, "SELECT id FROM recipes WHERE id=?", (body.recipe_id,)), "Recipe not found")
        title = ""
    elif not title:
        raise HTTPException(400, "Choose a recipe or type what you're having")
    return (body.date.isoformat(), body.slot, body.recipe_id, title, body.servings, body.note.strip())


@app.post("/api/plan")
async def add_to_plan(body: PlanIn):
    with db.connect() as con:
        return {"id": con.execute("INSERT INTO plan(date, slot, recipe_id, title, servings, note) VALUES(?,?,?,?,?,?)",
                                  _plan_values(con, body)).lastrowid}


@app.put("/api/plan/{entry_id}")
async def update_plan(entry_id: int, body: PlanIn):
    with db.connect() as con:
        need(db.row(con, "SELECT id FROM plan WHERE id=?", (entry_id,)), "That's no longer on the plan")
        con.execute("UPDATE plan SET date=?, slot=?, recipe_id=?, title=?, servings=?, note=? WHERE id=?",
                    (*_plan_values(con, body), entry_id))
    return {"ok": True}


class RandomIn(BaseModel):
    date: date
    replace: Optional[int] = None  # a dinner already on the plan, to roll again


@app.post("/api/plan/random")
async def random_dinner(body: RandomIn):
    """Pick a dinner at random, from recipes marked Meal (or with no type) that aren't on that week's plan."""
    start = week_of(body.date)
    with db.connect() as con:
        recipes = decorate(con, db.rows(con, "SELECT id, name, prep_min, cook_min FROM recipes"))
        used = {e["recipe_id"] for e in plan_between(con, start, start + timedelta(days=6))}
        types = {t.lower() for t in TYPES}
        dinners = []
        for r in recipes:
            has = {t.lower() for t in r["tags"]} & types
            if not has or "meal" in has:
                dinners.append(r)
        if not dinners:
            raise HTTPException(409, "There are no dinner recipes to pick from yet")
        left = [r for r in dinners if r["id"] not in used]
        if not left:
            raise HTTPException(409, "All your dinner recipes are already on this week's plan")
        pick = random.choice(left)
        if body.replace:
            need(db.row(con, "SELECT id FROM plan WHERE id=?", (body.replace,)), "That's no longer on the plan")
            con.execute("UPDATE plan SET recipe_id=?, title='', note='' WHERE id=?", (pick["id"], body.replace))
            entry = body.replace
        else:
            entry = con.execute("INSERT INTO plan(date, slot, recipe_id, servings) VALUES(?,'dinner',?,?)",
                                (body.date.isoformat(), pick["id"], options()["default_servings"])).lastrowid
    return {"id": entry, "recipe_id": pick["id"], "name": pick["name"]}


class MoveIn(BaseModel):
    date: date


@app.put("/api/plan/{entry_id}/move")
async def move_plan(entry_id: int, body: MoveIn):
    with db.connect() as con:
        con.execute("UPDATE plan SET date=? WHERE id=?", (body.date.isoformat(), entry_id))
    return {"ok": True}


@app.delete("/api/plan/{entry_id}")
async def delete_plan(entry_id: int):
    with db.connect() as con:
        con.execute("DELETE FROM plan WHERE id=?", (entry_id,))
    return {"ok": True}


# --------------------------------------------------------------------------- shopping list

def week_items(con, start: date):
    """Everything the week's recipes need, added together."""
    uses = []
    for e in db.rows(con, """SELECT p.servings AS want, r.name, r.servings, r.ingredients FROM plan p
            JOIN recipes r ON r.id = p.recipe_id WHERE p.date BETWEEN ? AND ? ORDER BY p.date, p.id""",
                     (start.isoformat(), (start + timedelta(days=6)).isoformat())):
        for p in ing.parse_text(e["ingredients"]):
            uses.append((p, e["want"] / e["servings"], e["name"]))
    return ing.combine(uses)


def shopping(con, start: date):
    week = start.isoformat()
    known = {r["key"]: r for r in db.rows(con, "SELECT * FROM shop_items")}
    states = {r["key"]: r for r in db.rows(con, "SELECT * FROM shop_state WHERE week=?", (week,))}
    items = []
    for key, it in week_items(con, start).items():
        k, s = known.get(key, {}), states.get(key, {})
        staple = bool(k["staple"]) if k.get("staple") is not None else key in ing.STAPLES
        state, more = s.get("state", ""), False
        if state in ("done", "have"):
            # Ticked off, then the plan changed so more is needed: put it back on the list.
            had = json.loads(s["amounts"])
            if any(q > had.get(u, 0) * 1.01 for u, q in it["amounts"].items()):
                state, more = "", True
        if not state and staple and not more:
            state = "have"
        items.append({"key": key, "name": it["name"], "amount": it["amount"], "sources": it["sources"],
                      "aisle": k.get("aisle") or ing.guess_aisle(it["name"], it["unit"]),
                      "staple": staple, "state": "" if state == "need" else state, "more": more})
    # Extras you didn't get carry over to the next week's list.
    for x in db.rows(con, "SELECT * FROM extras WHERE week=? OR (week<? AND done=0) ORDER BY id", (week, week)):
        items.append({"extra": x["id"], "key": f"extra-{x['id']}", "name": x["text"], "amount": "", "sources": [],
                      "aisle": x["aisle"], "staple": False, "state": "done" if x["done"] else "", "more": False})
    items.sort(key=lambda i: (ing.AISLES.index(i["aisle"]), i["name"].lower()))
    return items


@app.get("/api/shopping")
async def get_shopping(week: Optional[date] = None):
    start = week_of(week or date.today())
    with db.connect() as con:
        meals = db.row(con, "SELECT COUNT(*) AS n FROM plan WHERE recipe_id IS NOT NULL AND date BETWEEN ? AND ?",
                       (start.isoformat(), (start + timedelta(days=6)).isoformat()))["n"]
        return {"week": start.isoformat(), "meals": meals, "items": shopping(con, start)}


class StateIn(BaseModel):
    week: date
    key: str
    state: Literal["", "done", "have", "need"]


@app.put("/api/shopping/state")
async def set_shop_state(body: StateIn):
    start = week_of(body.week)
    with db.connect() as con:
        it = need(week_items(con, start).get(body.key), "That's no longer on the list")
        if body.state:
            con.execute("""INSERT INTO shop_state(week, key, state, amounts) VALUES(?,?,?,?)
                ON CONFLICT(week, key) DO UPDATE SET state=excluded.state, amounts=excluded.amounts""",
                        (start.isoformat(), body.key, body.state, json.dumps(it["amounts"])))
        else:
            con.execute("DELETE FROM shop_state WHERE week=? AND key=?", (start.isoformat(), body.key))
    return {"ok": True}


class ItemIn(BaseModel):
    key: str
    aisle: Optional[str] = None
    staple: Optional[bool] = None


def _aisle(a):
    if a not in ing.AISLES:
        raise HTTPException(400, "Unknown aisle")
    return a


@app.put("/api/shopping/item")
async def set_shop_item(body: ItemIn):
    """Remember the aisle for an ingredient, or that it's always in the cupboard."""
    with db.connect() as con:
        con.execute("INSERT INTO shop_items(key) VALUES(?) ON CONFLICT(key) DO NOTHING", (body.key,))
        if body.aisle is not None:
            con.execute("UPDATE shop_items SET aisle=? WHERE key=?", (_aisle(body.aisle), body.key))
        if body.staple is not None:
            con.execute("UPDATE shop_items SET staple=? WHERE key=?", (int(body.staple), body.key))
    return {"ok": True}


class ExtraIn(BaseModel):
    week: date
    text: str


@app.post("/api/extras")
async def add_extra(body: ExtraIn, request: Request):
    text = clean(body.text)[:120]
    if not text:
        raise HTTPException(400, "Type something to add")
    p = ing.parse(text) or {"name": text, "unit": ""}
    name = p["name"] or text
    with db.connect() as con:
        k = db.row(con, "SELECT aisle FROM shop_items WHERE key=?", (ing.key_of(name),))
        aisle = (k and k["aisle"]) or ing.guess_aisle(name, p["unit"])
        return {"id": con.execute("INSERT INTO extras(week, text, aisle, created_by) VALUES(?,?,?,?)",
                                  (week_of(body.week).isoformat(), text, aisle, user_of(request))).lastrowid}


class ExtraEdit(BaseModel):
    week: Optional[date] = None
    text: Optional[str] = None
    aisle: Optional[str] = None
    done: Optional[bool] = None


@app.put("/api/extras/{extra_id}")
async def update_extra(extra_id: int, body: ExtraEdit):
    with db.connect() as con:
        x = need(db.row(con, "SELECT * FROM extras WHERE id=?", (extra_id,)), "That's no longer on the list")
        text = clean(body.text)[:120] if body.text is not None else x["text"]
        if not text:
            raise HTTPException(400, "Type something to add")
        aisle = _aisle(body.aisle) if body.aisle is not None else x["aisle"]
        if body.aisle is not None:
            key = ing.key_of((ing.parse(text) or {}).get("name") or text)
            con.execute("INSERT INTO shop_items(key, aisle) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET aisle=excluded.aisle", (key, aisle))
        done = int(body.done) if body.done is not None else x["done"]
        # Ticking a carried-over extra files it under the week it was actually bought.
        week = week_of(body.week).isoformat() if body.done and body.week else x["week"]
        con.execute("UPDATE extras SET text=?, aisle=?, done=?, week=? WHERE id=?", (text, aisle, done, week, extra_id))
    return {"ok": True}


@app.delete("/api/extras/{extra_id}")
async def delete_extra(extra_id: int):
    with db.connect() as con:
        con.execute("DELETE FROM extras WHERE id=?", (extra_id,))
    return {"ok": True}


# --------------------------------------------------------------------------- HA sensors

def sensors():
    """[(entity_id, state, attributes)] for tonight's dinner and the shopping list."""
    today = date.today()
    with db.connect() as con:
        entries = plan_between(con, today, today + timedelta(days=6))
        items = [i for i in shopping(con, week_of(today)) if not i["state"]]
        recipe = None
        tonight = [e for e in entries if e["date"] == today.isoformat() and e["slot"] == "dinner"]
        main = next((e for e in tonight if e["recipe_id"]), None)
        if main:
            recipe = db.row(con, "SELECT name, servings, prep_min, cook_min, ingredients, steps, notes FROM recipes WHERE id=?", (main["recipe_id"],))

    def dinner_on(d):
        return ", ".join(e["name"] for e in entries if e["date"] == d.isoformat() and e["slot"] == "dinner")

    attrs = {"friendly_name": "Tonight's dinner", "icon": "mdi:silverware-fork-knife",
             "planned": bool(tonight),
             "tomorrow": dinner_on(today + timedelta(days=1)) or "Nothing planned",
             "week": [{"date": (today + timedelta(days=i)).isoformat(), "day": (today + timedelta(days=i)).strftime("%A"),
                       "dinner": dinner_on(today + timedelta(days=i))} for i in range(7)]}
    if recipe:
        attrs.update(servings=main["servings"], prep_minutes=recipe["prep_min"], cook_minutes=recipe["cook_min"],
                     total_minutes=recipe["prep_min"] + recipe["cook_min"], note=main["note"],
                     **({k: main[k] for k in ("kcal", "protein", "carbs", "fat") if main[k] is not None} if options()["show_nutrition"] else {}),
                     nutrition_estimated=main["estimated"],
                     ingredients=[ing.scaled(p, main["servings"] / recipe["servings"])
                                  for p in ing.parse_text(recipe["ingredients"]) if not p["heading"]][:60])
    # The whole recipe, for something that shows it, such as Kindle Paper. On its own sensor because it's long.
    # Home Assistant won't keep history for more than 16 KB of attributes, so an epic one is cut short.
    full = {"friendly_name": "Tonight's recipe", "icon": "mdi:book-open-variant", "date": today.isoformat(), "planned": bool(recipe)}
    if recipe:
        lines = ing.parse_text(recipe["ingredients"])[:60]
        steps, room = [], 9000
        for s in method_of(recipe):
            if len(s) > room:
                break
            steps.append(s)
            room -= len(s)
        full.update(servings=main["servings"], written_for=recipe["servings"], prep_minutes=recipe["prep_min"], cook_minutes=recipe["cook_min"],
                    ingredients=[{"heading": p["heading"], "text": ing.scaled(p, main["servings"] / recipe["servings"])[:200]} for p in lines],
                    method=steps, cut_short=len(steps) < len(method_of(recipe)), notes=recipe["notes"][:600], note=main["note"][:200],
                    also=[e["name"] for e in tonight if e is not main])
    return [
        ("sensor.dinner_recipe", (recipe["name"] if recipe else "Nothing planned")[:250], full),
        ("sensor.dinner_tonight", (dinner_on(today) or "Nothing planned")[:250], attrs),
        ("sensor.dinner_shopping_list", len(items), {
            "friendly_name": "Shopping list", "icon": "mdi:cart-outline", "unit_of_measurement": "items",
            "items": [f"{i['name']} ({i['amount']})" if i["amount"] else i["name"] for i in items][:100]}),
    ]


async def sensor_loop():
    """Push the sensors after every change, and once a minute so they survive an HA restart and roll over at midnight."""
    while True:
        try:
            changed.clear()
            if options()["publish_sensors"] and ha.available():
                for entity_id, state, attrs in sensors():
                    await ha.set_state(entity_id, state, attrs)
        except Exception:
            log.exception("sensor update failed")
        try:
            await asyncio.wait_for(changed.wait(), 60)
            await asyncio.sleep(1)  # let a burst of ticks settle
        except asyncio.TimeoutError:
            pass


# --------------------------------------------------------------------------- frontend

@app.get("/")
async def index():
    with open(os.path.join(HERE, "static", "index.html"), encoding="utf-8") as f:
        html = f.read().replace("{{VERSION}}", ASSETS)
    return Response(html, media_type="text/html", headers={"Cache-Control": "no-cache"})


app.mount("/static", StaticFiles(directory=os.path.join(HERE, "static")), name="static")


@app.get("/healthz", response_class=PlainTextResponse)
async def healthz():
    return "ok"
