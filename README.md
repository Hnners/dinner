# D.I.N.N.E.R. – Dishes, Ingredients, Nightly Nosh & Easy Recipes

A Home Assistant add-on for planning the week's meals, keeping your recipes, and getting a shopping
list that writes itself, in its own sidebar panel.

![D.I.N.N.E.R.](dinner/logo.png)

## Features

- **Recipes** with ingredients, method, photos, tags, favourites and search. Servings scale the amounts.
- **Import** from recipe websites by link, or by pasting the text
- **Meal plan** for the week, with recipes or quick entries like *Leftovers* and *Takeaway*
- **Macros** per serving, imported where the site lists them, with daily totals per person
- **Shopping list** built from the plan: matching ingredients added together, grouped by aisle, with
  your own extras and a list of things you always have in
- **Cooking view** with large text for a phone or tablet in the kitchen
- **Sensors** for tonight's dinner and the shopping list, for dashboards and automations

## Install

1. In Home Assistant, go to **Settings → Add-ons → Add-on store**, open the **⋮** menu and choose
   **Repositories**.
2. Add `https://github.com/Hnners/dinner` and close the dialog.
3. Find **D.I.N.N.E.R.** in the store, install it, turn on **Show in sidebar**, and start it.

Anyone with a Home Assistant login can use it, including from the companion app.
See [dinner/DOCS.md](dinner/DOCS.md) for how it all works, the options and the sensors.

## Development

```bash
cd dinner
pip install -r requirements.txt pytest
DINNER_DATA=./data python -m uvicorn app.main:app --reload --port 8099
python -m pytest
```

Then open <http://localhost:8099>. To test the sensors, add
`HA_URL=http://homeassistant.local:8123 HA_TOKEN=<long-lived token>`.

```
dinner/
  config.yaml          add-on manifest
  app/ingredients.py   reads, scales and adds up ingredients
  app/importer.py      reads recipes from web pages and pasted text
  app/main.py          FastAPI API and sensors
  app/db.py            SQLite schema
  app/ha.py            Home Assistant API
  app/static/          front end: plain HTML/CSS/JS, no build step
  tests/
```
