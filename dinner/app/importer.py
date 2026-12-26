"""Getting a recipe out of a web page, or out of text copied from one.

Most recipe sites put a machine-readable copy of the recipe in the page for search engines
(schema.org/Recipe, as JSON-LD). read_page() uses that and doesn't try to guess from the layout.
"""
import asyncio
import html
import ipaddress
import json
import re
import socket
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx

from . import ingredients as ing

# Says plainly what we are. Sites that turn it away are left alone: use the paste option for those.
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; DINNER-recipe-importer/0.2; +https://github.com/Hnners/dinner)",
           "Accept-Language": "en-GB,en;q=0.8"}


class ImportFailed(Exception):
    pass


# --------------------------------------------------------------------------- fetching

async def _check_public(url):
    """Only fetch from the public internet, never from the home network the add-on sits on."""
    u = urlsplit(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ImportFailed("That doesn't look like a web link")
    try:
        port = u.port or (443 if u.scheme == "https" else 80)
        found = await asyncio.get_running_loop().getaddrinfo(u.hostname, port, type=socket.SOCK_STREAM)
    except (OSError, UnicodeError, ValueError):
        raise ImportFailed(f"Couldn't find {u.hostname}. Check the link")
    if not all(ipaddress.ip_address(a[4][0].split("%")[0]).is_global for a in found):
        raise ImportFailed("That link points at a home network address, not a website")


async def fetch(url, max_bytes):
    """(final url, content type, body) of a public web page or picture."""
    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=20) as c:
            for _ in range(6):
                await _check_public(url)
                async with c.stream("GET", url) as r:
                    if r.is_redirect:
                        url = urljoin(url, r.headers.get("location", ""))
                        continue
                    host = urlsplit(url).hostname
                    if r.status_code in (401, 402, 403, 429, 451, 503):
                        raise ImportFailed(f"{host} won't let the add-on read that page. Copy the recipe and paste the text instead")
                    if r.status_code >= 400:
                        raise ImportFailed(f"{host} said the page isn't there (error {r.status_code}). Check the link")
                    body = bytearray()
                    async for chunk in r.aiter_bytes():
                        body += chunk
                        if len(body) > max_bytes:
                            raise ImportFailed("That page is too big to read")
                    return url, r.headers.get("content-type", ""), bytes(body)
        raise ImportFailed("That link keeps redirecting")
    except (httpx.HTTPError, httpx.InvalidURL):
        raise ImportFailed("Couldn't reach that website. Try again, or paste the recipe's text instead")


def decode(body, content_type):
    m = re.search(r"charset=[\"']?([\w-]+)", content_type, re.I) or re.search(rb"<meta[^>]+charset=[\"']?([\w-]+)", body[:4096], re.I)
    name = m.group(1) if m else "utf-8"
    try:
        return body.decode(name if isinstance(name, str) else name.decode(), "replace")
    except LookupError:
        return body.decode("utf-8", "replace")


# --------------------------------------------------------------------------- structured data

class _Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.blocks, self.image, self._on = [], "", False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "script" and "ld+json" in (a.get("type") or "").lower():
            self._on = True
            self.blocks.append("")
        if tag == "meta" and a.get("property") == "og:image" and not self.image:
            self.image = a.get("content") or ""

    def handle_data(self, data):
        if self._on:
            self.blocks[-1] += data

    def handle_endtag(self, tag):
        if tag == "script":
            self._on = False


def _load(block):
    block = re.sub(r"^\s*(?:<!--|/\*.*?\*/|//<!\[CDATA\[|<!\[CDATA\[)|(?:-->|//\]\]>|\]\]>)\s*$", "", block.strip()).strip().rstrip(";")
    try:
        return json.loads(block, strict=False)
    except (ValueError, RecursionError):
        return None


def _types(node):
    t = node.get("@type") or ""
    return [str(x).split("/")[-1].lower() for x in (t if isinstance(t, list) else [t])]


def _find(node, out, depth=0):
    if depth > 12:
        return
    if isinstance(node, list):
        for n in node:
            _find(n, out, depth + 1)
    elif isinstance(node, dict):
        if "recipe" in _types(node):
            out.append(node)
        for v in node.values():
            if isinstance(v, (dict, list)):
                _find(v, out, depth + 1)


def text(v):
    """Plain one-line text from whatever the site put there."""
    if isinstance(v, list):
        v = v[0] if v else ""
    if isinstance(v, dict):
        v = v.get("text") or v.get("name") or v.get("@value") or ""
    s = html.unescape(html.unescape(str(v if v is not None else "")))
    s = re.sub(r"<[^>]*>", " ", s)
    s = re.sub(r"[\s\u200b\u00ad▢□☐]+", " ", s).strip()
    return re.sub(r"\s+([,.;:)])", r"\1", s)


def _listed(v):
    return v if isinstance(v, list) else [] if v is None else [v]


def _heading(s):
    """'For the sauce' in a list of ingredients is a heading, not something to buy."""
    return f"# {s.rstrip(':')}" if re.fullmatch(r"for the [^\d,]{2,40}", s, re.I) else s


def _lines(s):
    """Split a block of text or HTML into lines."""
    s = html.unescape(str(s))
    s = re.sub(r"</(?:p|li|div|h\d)>|<br\s*/?>", "\n", s, flags=re.I)
    return [t for t in (text(x) for x in s.splitlines()) if t]


def minutes(v):
    """'PT1H30M', '1 hr and 30 mins' or 90 -> 90."""
    s = text(v).lower()
    m = re.fullmatch(r"p(?:(\d+)d)?(?:t(?:([\d.]+)h)?(?:([\d.]+)m)?(?:[\d.]+s)?)?", s)
    if m:
        d, h, mi = (float(x or 0) for x in m.groups())
        return min(10000, round(d * 1440 + h * 60 + mi))
    h = re.search(r"([\d.]+)\s*h", s)
    mi = re.search(r"(\d+)\s*m", s)
    if h or mi:
        return min(10000, round(float(h.group(1).strip(".") or 0) * 60 if h else 0) + (int(mi.group(1)) if mi else 0))
    return int(s) if s.isdigit() and int(s) <= 10000 else 0


def servings(v):
    for x in _listed(v):
        m = re.search(r"\d+", text(x))
        if m and 1 <= int(m.group()) <= 100:
            return int(m.group())
    return None


def _steps(v):
    out = []
    for s in _listed(v):
        if isinstance(s, str):
            out += _lines(s)
        elif isinstance(s, dict) and s.get("itemListElement"):
            inner = _steps(s["itemListElement"])
            name = text(s.get("name")).rstrip(":")
            if inner and name and "howtosection" in _types(s):
                inner[0] = f"{name}: {inner[0]}"
            out += inner
        elif isinstance(s, dict):
            out += _lines(s.get("text") or s.get("name") or "")
    return out


def _image(v, base):
    for x in _listed(v):
        u = (x.get("url") or x.get("contentUrl")) if isinstance(x, dict) else x
        u = u[0] if isinstance(u, list) and u else u
        if isinstance(u, str) and u.strip():
            u = urljoin(base, html.unescape(u.strip()))
            if urlsplit(u).scheme in ("http", "https"):
                return u
    return ""


def _amount(v):
    """'35 grams protein' -> 35.0"""
    m = re.search(r"\d[\d,]*(?:\.\d+)?|\.\d+", text(v))
    n = float(m.group().replace(",", "")) if m else None
    return n if n is not None and n <= 10000 else None


def _calories(v):
    s = text(v)
    m = re.search(r"([\d.,]+)\s*(?:k?cal)", s, re.I)
    if m:
        return _amount(m.group(1))
    n = _amount(s)
    return round(n / 4.184) if n is not None and re.search(r"kj|kilojoule", s, re.I) else n


def _nutrition(n):
    n = next((x for x in _listed(n) if isinstance(x, dict)), {})
    return {"kcal": _calories(n.get("calories")), "protein": _amount(n.get("proteinContent")),
            "carbs": _amount(n.get("carbohydrateContent")), "fat": _amount(n.get("fatContent"))}


_LABELS = {"kcal": r"kcals?|calories|energy", "protein": "protein", "carbs": r"carbs?|carbohydrates?", "fat": r"(?:total )?fat"}


def _nutrition_line(s):
    """('protein', 35.0) from a line that is only that: 'protein 35g', '35g protein' or '431kcal'."""
    s = re.sub(r"^[\d.,]+\s*kj\s*/\s*", "", s.strip(), flags=re.I)
    num = r"(\d[\d,]*(?:\.\d+)?)"
    for k, label in _LABELS.items():
        unit = r"\s*k?cals?" if k == "kcal" else r"\s*(?:g|grams)"
        m = (re.fullmatch(rf"(?:{label})\s*:?\s*{num}(?:{unit})?", s, re.I)
             or re.fullmatch(rf"{num}\s*(?:{label})", s, re.I) if k == "kcal"
             else re.fullmatch(rf"(?:{label})\s*:?\s*{num}{unit}", s, re.I) or re.fullmatch(rf"{num}{unit}\s*(?:of )?(?:{label})", s, re.I))
        if m:
            return k, _amount(m.group(1))
    return None


_TYPES = [("Dessert", "desserts?|puddings?|sweets?"), ("Snack", "snacks?|canap[eé]s?|nibbles"), ("Breakfast", "breakfasts?|brunch"),
          ("Side", "sides?|side dish(?:es)?|accompaniments?"), ("Baking", "baking|bakes?|cakes?|biscuits?|cookies?|breads?"),
          ("Drink", "drinks?|cocktails?|beverages?|smoothies?"),
          ("Meal", "mains?|main course|dinner|supper|lunch|entr[eé]es?")]


def guess_types(category):
    """The site's own category ('Dinner, Main course') as our ready-made tags."""
    return [t for t, rx in _TYPES if re.search(rf"\b(?:{rx})\b", category, re.I)]


def read_page(page, url):
    p = _Page()
    p.feed(page)
    p.close()
    found = []
    for b in p.blocks:
        _find(_load(b), found)
    found = [r for r in found if r.get("recipeIngredient") or r.get("ingredients") or r.get("recipeInstructions")]
    if not found:
        raise ImportFailed("There's no recipe D.I.N.N.E.R. can read on that page. Copy the recipe and paste the text instead")
    r = max(found, key=lambda x: len(_listed(x.get("recipeIngredient") or x.get("ingredients"))))
    lines = []
    for i in _listed(r.get("recipeIngredient") or r.get("ingredients")):
        lines += _lines(i) if isinstance(i, str) else [text(i)]
    prep, cook = minutes(r.get("prepTime")), minutes(r.get("cookTime"))
    if not prep and not cook:
        cook = minutes(r.get("totalTime"))
    words = []
    for k in ("keywords", "recipeCategory", "recipeCuisine"):
        for w in _listed(r.get(k)):
            words += [x.strip().lower() for x in text(w).split(",")]
    return {"name": text(r.get("name")), "description": text(r.get("description"))[:600], "servings": servings(r.get("recipeYield")),
            "prep_min": prep, "cook_min": cook, "ingredients": "\n".join(_heading(x) for x in lines if x),
            "steps": "\n".join(_steps(r.get("recipeInstructions"))), "notes": "", "source": url,
            "photo_url": _image(r.get("image"), url) or _image(p.image, url), "words": words,
            **_nutrition(r.get("nutrition")),
            "category": ", ".join(text(c) for c in _listed(r.get("recipeCategory")))}


# --------------------------------------------------------------------------- pasted text

H_INGS = re.compile(r"^(?:the\s+)?ingredients\b(?:\s+list)?[\s:]*$", re.I)
H_STEPS = re.compile(r"^(?:the\s+)?(?:method|instructions?|directions?|preparation|steps|how to make(?: it)?|what to do)[\s:]*$", re.I)
H_NOTES = re.compile(r"^(?:(?:recipe|cook'?s?)\s+)?(?:notes?|tips?)[\s:]*$", re.I)
H_END = re.compile(r"^(?:nutrition\b.*|comments?\b.*|reviews?\b.*|you (?:may|might) also like.*|related\b.*|more recipes.*|advertisement|share this.*|equipment|goes well with)[\s:]*$", re.I)
TIME = r"((?:\d+\s*(?:hours?|hrs?|h)\b)?(?:\s*(?:and|,)?\s*\d+\s*(?:minutes?|mins?|m)\b)?)"
JUNK = re.compile(r"^(?:step\s*)?\d+[.):]?$|^(?:save|print|share|rate|jump to recipe|easy|more effort|a challenge|preparation and cooking time|deselect all|select all|advertisement)$", re.I)
META = re.compile(r"^(?:(?:prep|cook|total|preparation|cooking|ready)\b.{0,12}(?:\d.*|:)?|serves\b.*|servings?\b.*|makes\b.*|yield\b.*|\d+\s*(?:hrs?|hours?|mins?|minutes?)\b.{0,20})$", re.I)


def _clean_line(s):
    return re.sub(r"^\s*[•▢□☐*·\-–]\s*", "", text(s)).strip()


def read_text(raw):
    lines = [x for x in (_clean_line(s) for s in raw.splitlines()) if x]
    if not lines:
        raise ImportFailed("Paste the recipe's text first")
    # A label on one line with its number on the next: "protein" / "35g"
    joined = []
    for s in lines:
        if joined and re.fullmatch("|".join(_LABELS.values()), joined[-1], re.I) and re.fullmatch(r"[\d.,]+\s*(?:g|kcal)?", s, re.I):
            joined[-1] += " " + s
        else:
            joined.append(s)
    macros, lines = dict.fromkeys(_LABELS), []
    for s in joined:
        hits = [_nutrition_line(x) for x in re.split(r"[,;|•](?!\d)", s) if x.strip()]
        for k, v in filter(None, hits):
            macros[k] = v if macros[k] is None else macros[k]
        if not hits or None in hits:
            lines.append(s)
    part, parts = "top", {"top": [], "ings": [], "steps": [], "notes": [], "end": []}
    for s in lines:
        for name, rx in (("ings", H_INGS), ("steps", H_STEPS), ("notes", H_NOTES), ("end", H_END)):
            if rx.match(s):
                part = name
                break
        else:
            if not JUNK.match(s):
                parts[part].append(s)
    top = parts["top"]
    if not parts["ings"]:
        # No headings to go by: short lines starting with an amount are ingredients, and what follows is the method.
        def is_ing(s):
            p = ing.parse(s)
            return bool(p and p["qty"] is not None and len(s) < 90 and not META.match(s))
        idx = [i for i, s in enumerate(top) if i and is_ing(s)]
        if idx:
            a, b = idx[0], idx[-1] + 1
            # "salt and pepper" and the like, straight after the last amount
            while b < len(top) and len(top[b]) < 40 and not top[b].endswith((".", "!")):
                b += 1
            parts["ings"], parts["steps"] = top[a:b], parts["steps"] or top[b:]
            top = top[:a]
    whole = "\n".join(lines[:60])

    def after(label):
        found = re.finditer(rf"\b{label}(?:aration|ing)?(?:\s*time)?\s*:?\s*{TIME}", whole, re.I)
        return next((minutes(m.group(1)) for m in found if m.group(1)), 0)

    serves = re.search(r"\b(?:serves|servings|makes|yield)\s*:?\s*(\d+)", whole, re.I) or re.search(r"\b(\d+)\s+servings\b", whole, re.I)
    prep, cook = after("prep"), after("cook")
    plain = [s for s in top if not META.match(s)]
    if not parts["ings"] and not parts["steps"]:
        raise ImportFailed("Couldn't tell which part is the ingredients. Put the word Ingredients on its own line above them, and Method above the steps")
    return {"name": plain[0][:120] if plain else "", "description": next((s for s in plain[1:] if len(s) > 40), "")[:600],
            "servings": servings(serves.group(1)) if serves else None, "prep_min": prep, "cook_min": cook or (0 if prep else after("total")),
            "ingredients": "\n".join(_heading(s) for s in parts["ings"] if not META.match(s)), "steps": "\n".join(parts["steps"]),
            "notes": "\n".join(parts["notes"]), "source": "", "photo_url": "", "words": [], **macros}
