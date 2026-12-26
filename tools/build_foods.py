"""Builds dinner/app/foods.json from tools/foods.txt and the USDA SR Legacy figures.

Only needed when foods.txt changes:
    npm pack tempo-food-db && tar xzf tempo-food-db-*.tgz
    python tools/build_foods.py package/data/tempolife-foods.json

The figures are the USDA's (FoodData Central, SR Legacy, public domain), read from that package's copy.
Rows it marks as coming from anywhere else are ignored.
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
usda = {}
for r in json.load(open(sys.argv[1], encoding="utf-8")):
    if r["source"] == "usda_sr_legacy":
        usda.setdefault(re.sub(r"\s+", " ", r["name"]).strip(), []).append(r)

foods, seen, problems, minor = [], {}, [], False
for n, line in enumerate(open(os.path.join(HERE, "foods.txt"), encoding="utf-8"), 1):
    line = line.strip()
    if line.startswith("# ---"):
        minor = "herbs, spices" in line  # too little is used for a missing amount to matter
    if not line or line.startswith("#"):
        continue
    label, name, weights, aliases = line.split("|")
    name, _, kcal = name.partition("@")
    rows = usda.get(name, [])
    if kcal:
        rows = [r for r in rows if r["kcal_per_100g"] == float(kcal)]
    figures = {(r["kcal_per_100g"], r["protein_g"], r["carbs_g"], r["fat_g"]) for r in rows}
    if len(figures) != 1:
        problems.append(f"line {n}: {name!r} matches {len(figures)} sets of figures {sorted(figures)}")
        continue
    r = rows[0]
    grams = {}
    for w in filter(None, weights.split(",")):
        k, v = w.split("=")
        grams[k.strip()] = float(v)
    names = [a.strip() for a in aliases.split(",")]
    for a in names:
        if a in seen:
            problems.append(f"line {n}: {a!r} is already used by {seen[a]}")
        seen[a] = label
    foods.append({"name": label, "usda": name, "kcal": r["kcal_per_100g"], "protein": r["protein_g"],
                  # American carbohydrate figures include fibre; UK labels don't
                  "carbs": round(max(0, (r["carbs_g"] or 0) - (r["fiber_g"] or 0)), 1), "fat": r["fat_g"],
                  "grams": grams, "names": names, **({"minor": True} if minor else {})})
if len({f["name"] for f in foods}) != len(foods):
    problems.append("two foods share a label")
if problems:
    sys.exit("\n".join(problems))
out = os.path.join(HERE, "..", "dinner", "app", "foods.json")
with open(out, "w", encoding="utf-8") as f:
    f.write("[\n" + ",\n".join(json.dumps(x, ensure_ascii=False) for x in foods) + "\n]\n")
print(f"{len(foods)} foods, {len(seen)} names")
