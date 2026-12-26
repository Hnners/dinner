"""SQLite storage for D.I.N.N.E.R. Everything lives in /data so it is included in HA backups."""
import os
import sqlite3
from contextlib import contextmanager

DATA_DIR = os.environ.get("DINNER_DATA", "/data")
DB_PATH = os.path.join(DATA_DIR, "dinner.db")
PHOTOS_DIR = os.path.join(DATA_DIR, "photos")

# Ingredients and steps are stored as the text the cook typed, one per line, and read by
# ingredients.py when needed, so a better reader improves old recipes too.
# The shopping list isn't stored: it's worked out from the plan each time. Only what you've
# done to it (ticked, already got) and your own extras are kept.
SCHEMA = """
CREATE TABLE IF NOT EXISTS recipes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    servings INTEGER NOT NULL DEFAULT 2,
    prep_min INTEGER NOT NULL DEFAULT 0,
    cook_min INTEGER NOT NULL DEFAULT 0,
    ingredients TEXT NOT NULL DEFAULT '',
    steps TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    favourite INTEGER NOT NULL DEFAULT 0,
    kcal REAL, protein REAL, carbs REAL, fat REAL,   -- per serving; NULL = not known
    created_by TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE COLLATE NOCASE
);
CREATE TABLE IF NOT EXISTS recipe_tags (
    recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (recipe_id, tag_id)
);
CREATE TABLE IF NOT EXISTS photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    recipe_id INTEGER NOT NULL REFERENCES recipes(id) ON DELETE CASCADE,
    stored_name TEXT NOT NULL,
    thumb_name TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_photos_recipe ON photos(recipe_id);
CREATE TABLE IF NOT EXISTS plan (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,                     -- YYYY-MM-DD
    slot TEXT NOT NULL DEFAULT 'dinner',    -- breakfast | lunch | dinner | snack
    recipe_id INTEGER REFERENCES recipes(id) ON DELETE SET NULL,
    title TEXT NOT NULL DEFAULT '',         -- for entries that aren't a recipe: Leftovers, Takeaway...
    servings INTEGER NOT NULL DEFAULT 2,
    note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_plan_date ON plan(date);
CREATE TABLE IF NOT EXISTS shop_state (
    week TEXT NOT NULL,                     -- first day of the week
    key TEXT NOT NULL,                      -- ingredients.key_of()
    state TEXT NOT NULL,                    -- done | have | need (need = a staple that has run out)
    amounts TEXT NOT NULL DEFAULT '{}',     -- how much was wanted at the time, to spot if it goes up
    PRIMARY KEY (week, key)
);
CREATE TABLE IF NOT EXISTS shop_items (     -- what we've learnt about an ingredient
    key TEXT PRIMARY KEY,
    aisle TEXT,
    staple INTEGER
);
CREATE TABLE IF NOT EXISTS food_match (     -- corrections to how an ingredient's nutrition is estimated
    key TEXT PRIMARY KEY,                   -- ingredients.key_of()
    kind TEXT NOT NULL,                     -- food | own | skip
    food TEXT,                              -- a name from foods.json, for kind = food
    each REAL,                              -- grams for one, where it's counted rather than weighed
    kcal REAL, protein REAL, carbs REAL, fat REAL   -- per 100g off the packet, for kind = own
);
CREATE TABLE IF NOT EXISTS extras (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    week TEXT NOT NULL,
    text TEXT NOT NULL,
    aisle TEXT NOT NULL,
    done INTEGER NOT NULL DEFAULT 0,
    created_by TEXT NOT NULL DEFAULT ''
);
"""


def init():
    os.makedirs(PHOTOS_DIR, exist_ok=True)
    with connect() as con:
        con.executescript(SCHEMA)
        # Columns added since 0.1.0, for databases made by an older version
        have = {r["name"] for r in con.execute("PRAGMA table_info(recipes)")}
        for col in ("kcal", "protein", "carbs", "fat"):
            if col not in have:
                con.execute(f"ALTER TABLE recipes ADD COLUMN {col} REAL")


@contextmanager
def connect():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        yield con
        con.commit()
    finally:
        con.close()


def rows(con, sql, params=()):
    return [dict(r) for r in con.execute(sql, params).fetchall()]


def row(con, sql, params=()):
    r = con.execute(sql, params).fetchone()
    return dict(r) if r else None
