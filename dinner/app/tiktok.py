"""Recipes from TikTok links.

The caption, author and cover picture are read from the video's public page. (TikTok's oEmbed lookup
stopped including them in 2026.) The caption is often one long run of text, so this works out where the
ingredients and the method start and splits them up. Anything only said or shown in the video can't be read.
"""
import asyncio
import json
import logging
import re
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit

import httpx

from . import importer
from . import ingredients as ing
from .importer import ImportFailed

log = logging.getLogger("dinner.tiktok")


def is_tiktok(url):
    host = (urlsplit(url).hostname or "").lower()
    return host == "tiktok.com" or host.endswith(".tiktok.com")


def _video(url):
    """The plain address of a video, without the tracking, or None if this isn't one yet."""
    m = re.match(r"/(@[^/]*)/(video|photo)/(\d+)", urlsplit(url).path)
    return f"https://www.tiktok.com/{m.group(1)}/{m.group(2)}/{m.group(3)}" if m and is_tiktok(url) else None


async def _follow(url):
    """Share links (vm.tiktok.com/...) redirect to the video. Follow them only that far."""
    try:
        async with httpx.AsyncClient(headers=importer.HEADERS, timeout=20) as c:
            for _ in range(6):
                if _video(url):
                    return _video(url)
                await importer._check_public(url)
                async with c.stream("GET", url) as r:
                    if not r.is_redirect:
                        return None
                    url = urljoin(url, r.headers.get("location", ""))
    except (httpx.HTTPError, httpx.InvalidURL):
        raise ImportFailed("Couldn't reach TikTok. Try again in a minute")
    return None


class _Page(HTMLParser):
    """The page's JSON blocks and its description tags."""

    def __init__(self):
        super().__init__()
        self.blocks, self.meta, self._on = {}, {}, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "script" and (a.get("type") or "").lower() == "application/json" and a.get("id"):
            self._on = a["id"]
            self.blocks[self._on] = ""
        if tag == "meta" and a.get("content"):
            self.meta.setdefault((a.get("property") or a.get("name") or "").lower(), a["content"])

    def handle_data(self, data):
        if self._on:
            self.blocks[self._on] += data

    def handle_endtag(self, tag):
        if tag == "script":
            self._on = None


def _find_video(node, vid, depth=0):
    """The JSON object describing this video, wherever TikTok keeps it this month."""
    if depth > 14:
        return None
    if isinstance(node, dict) and str(node.get("id")) == vid and isinstance(node.get("desc"), str) and "author" in node:
        return node
    for x in node.values() if isinstance(node, dict) else node if isinstance(node, list) else ():
        if isinstance(x, (dict, list)):
            found = _find_video(x, vid, depth + 1)
            if found:
                return found
    return None


def read_page(page, video):
    """(caption, author, cover picture) from a video's page. Any of them can be empty."""
    p = _Page()
    p.feed(page)
    p.close()
    vid = video.rsplit("/", 1)[-1]
    for block in p.blocks.values():
        try:
            item = _find_video(json.loads(block, strict=False), vid)
        except (ValueError, RecursionError):
            continue
        if not item:
            continue
        # Longer captions also come in paragraphs, which keep their line breaks
        paras = [c["desc"] for c in item.get("contents") or [] if isinstance(c, dict) and isinstance(c.get("desc"), str)]
        caption = max(("\n".join(paras), item["desc"]), key=lambda t: (len(re.sub(r"\s", "", t)) // 10, t.count("\n")))
        a = item["author"]
        author = (a.get("nickname") or a.get("uniqueId") or "") if isinstance(a, dict) else str(a)
        v = item.get("video") if isinstance(item.get("video"), dict) else {}
        cover = next((v[k] for k in ("originCover", "cover", "dynamicCover") if isinstance(v.get(k), str) and v[k].startswith("https://")), "")
        return caption, author, cover
    # The description tag: '12 Likes, 3 Comments. TikTok video from Name (@name): “caption”. ...'
    d = p.meta.get("og:description") or p.meta.get("description") or ""
    m = re.search(r"[“\"](.+)[”\"]", d, re.S)
    if not m:
        log.info("No caption on TikTok's page for %s: %d characters, blocks %s, tags %s", video, len(page), list(p.blocks), list(p.meta)[:12])
    cover = p.meta.get("og:image", "")
    return m.group(1) if m else "", "", cover if cover.startswith("https://") else ""


async def fetch(url):
    video = await _follow(url)
    if not video:
        raise ImportFailed("That isn't a link to one TikTok video. In TikTok, press Share, then Copy link")
    caption = author = cover = ""
    try:
        _, kind, raw = await importer.fetch(video, 8 * 1024 * 1024)
        caption, author, cover = await asyncio.to_thread(read_page, importer.decode(raw, kind), video)
    except ImportFailed as e:
        log.info("TikTok didn't give the page for %s: %s", video, e)
    r = read_caption(caption)
    if not caption.strip():
        r["warning"] = "TikTok wouldn't hand over the caption. The link is filled in, so you can type the rest in while you watch."
    who = importer.text(author) or urlsplit(video).path.split("/")[1]
    if len(who) > 1:
        r["description"] = f"From {who} on TikTok"
    r.update(source=video, photo_url=cover)
    return r


# --------------------------------------------------------------------------- captions

EMOJI = "\u2190-\u21ff\u2300-\u27bf\u2b00-\u2bff\u3030\ufe0f\u200d\u20e3\U0001f000-\U0001faff\U000e0020-\U000e007f"
BULLET = re.compile(rf"[{EMOJI}•▪●◦·*]+|(?:^|\s)[-–—](?=\s)")

_WORDS_I = r"ingredients?(?: list)?|what you(?:['’]ll| will)? need|you(?:['’]ll| will) need|shopping list"
_WORDS_M = r"method|instructions?|directions?|how to make(?: it| this| them)?|steps|recipe steps|what to do"
_AFTER = rf"\s*(?:\([^)]{{0,40}}\)|for \d+|\(?serves \d+\)?)?\s*(?:[:\-–—\n{EMOJI}•]|$)"
HEAD_I = re.compile(rf"(?:^|(?<=[\s{EMOJI}]))(?:{_WORDS_I})(?={_AFTER})[^\S\n]*(?:\([^)]{{0,40}}\))?[ :\-–—]*", re.I)
HEAD_M = re.compile(rf"(?:^|(?<=[\s{EMOJI}]))(?:{_WORDS_M})(?={_AFTER})[ :\-–—]*", re.I)
# Without punctuation it has to look like a heading: 'Ingredients 500g chicken ... Method Fry the ...'
HEAD_I2 = re.compile(rf"(?:^|(?<=\s))(?:Ingredients|INGREDIENTS)\s+(?={ing.NUM})")
HEAD_M2 = re.compile(r"(?:^|(?<=\s))(?:Method|METHOD|Instructions|INSTRUCTIONS|Directions|DIRECTIONS)\s+(?=[A-Z0-9])")
NUMBERED = re.compile(rf"(?:^|(?<=[\s{EMOJI}]))(?:step\s*)?\d{{1,2}}(?:[.):]|\s*[-–])\s*(?=[A-Z])|(?:^|(?<=\s))step\s*\d{{1,2}}\s+", re.I)
VERBS = ("Add|Air ?fry|Arrange|Bake|Beat|Blend|Boil|Bring|Brown|Brush|Chop|Coat|Combine|Cook|Cover|Crush|Cut|Dice|Dissolve|Drain|Drizzle|Fill|"
         "First|Fold|Fry|Grill|Heat|In a|In the|Knead|Layer|Leave|Line|Marinate|Mash|Melt|Mix|Once|Place|Pour|Pop|Preheat|Pre-heat|Put|Reduce|"
         "Rinse|Roast|Roll|Rub|Saut[eé]|Sear|Season|Serve|Simmer|Slice|Spread|Sprinkle|Start|Start by|Stir|Take|Then|Toast|Top with|Toss|Transfer|Whisk|Wrap")
DOING = re.compile(rf"(?:^|(?<=[\s.!]))(?:{VERBS})\s+(?=\w)")
CHATTER = re.compile(r"^(?:follow|save|like|comment|share|tag|link in|enjoy|full recipe|let me know|happy cooking|recipe (?:below|in)|more recipes|"
                     r"don['’]t forget|you need to|bon app)\b", re.I)
_N = r"(\d[\d,]*(?:\.\d+)?)"
_NOT_FOOD = r"(?!\s*(?:powder|bar|shake|yog|milk|free|ball|pasta|bread|wrap))"
MACROS = {"kcal": [rf"{_N}\s*(?:kcals?|cals?|calories)\b", rf"\b(?:calories|kcals?|cals)\s*[:\-]?\s*{_N}"],
          "protein": [rf"{_N}\s*g\s*(?:of\s+)?protein\b{_NOT_FOOD}", rf"\bprotein\s*[:\-]?\s*{_N}\s*g\b", rf"\bP\s*[:\-]\s*{_N}\s*g?\b"],
          "carbs": [rf"{_N}\s*g\s*(?:of\s+)?(?:carbs?|carbohydrates?)\b", rf"\b(?:carbs?|carbohydrates?)\s*[:\-]?\s*{_N}\s*g\b", rf"\bC\s*[:\-]\s*{_N}\s*g?\b"],
          "fat": [rf"{_N}\s*g\s*(?:of\s+)?fats?\b{_NOT_FOOD}", rf"\bfats?\s*[:\-]?\s*{_N}\s*g\b", rf"\bF\s*[:\-]\s*{_N}\s*g?\b"]}
SERVES = re.compile(r"\(?\b(?:serves|servings?|feeds|makes)\s*:?\s*(\d{1,2})\b(?:\s*(?:people|servings|portions))?\)?|\b(\d{1,2})\s+(?:servings|portions)\b", re.I)


def _macros(s):
    """Take the calories and macros out of the caption, so '45g protein' isn't bought at the shop."""
    found, spans = dict.fromkeys(MACROS), []
    for k, patterns in MACROS.items():
        for p in patterns:
            m = re.search(p, s, 0 if "\\bP" in p or "\\bC\\s" in p or "\\bF" in p else re.I)
            if m:
                found[k] = float(m.group(1).replace(",", ""))
                spans.append(m.span())
                break
    if sum(v is not None for v in found.values()) < 2 and found["kcal"] is None:
        return dict.fromkeys(MACROS), s
    for a, b in sorted(spans, reverse=True):
        s = s[:a] + " " + s[b:]
    s = re.sub(r"\b(?:macros|nutrition(?:al info)?)\b(?:\s*\(?per (?:serving|portion)\)?)?\s*:?|\bper (?:serving|portion)\b\s*:?", " ", s, flags=re.I)
    return found, re.sub(r"(?:[ \t]*[|,/;]){2,}[ \t]*", " ", s)


def _plain(s):
    s = re.sub(rf"[{EMOJI}]+", " ", s)
    s = re.sub(r"\s+", " ", s)
    return re.sub(r"\s+([,.;:!?)])", r"\1", s).strip(" -–—|:,•*")


QTY = re.compile(rf"(?:{ing.NUM})(?:\s*[-–]\s*{ing.NUM})?\s*(?:[x×]\s*)?(?=[A-Za-z(\d])")
# Words before a number that mean it belongs to what came before: '2 x 400g', '1 tin (400g)', '1 or 2'
JOINS = {"x", "×", "or", "to", "about", "approx", "around", "roughly", "of", "plus", "+", "-", "–", "tin", "tins", "can", "cans", "jar", "jars", "pack", "packet",
         "at", "for", "into", "and", "&"}


def _split_ingredients(s):
    """'500g chicken 2 tbsp soy sauce, 1 onion, chopped' -> one line each."""
    out = []
    # 'For the sauce 2 tbsp honey' or 'For the sauce:' is a heading wherever it turns up
    s = re.sub(rf"(?:^|(?<=[\s.,;]))(for (?:the|your) [a-z' &-]{{2,40}}?)\s*(?::|(?=\s(?:{ing.NUM}|salt\b))|(?=\n|$))\s*", r"\n\1\n", s, flags=re.I)
    for chunk in BULLET.sub("\n", s).splitlines():
        # break before each amount, unless it goes with the word in front
        cuts = [0]
        for m in QTY.finditer(chunk):
            before = chunk[:m.start()].rstrip()
            if not before or chunk[m.start() - 1] not in " ,;" or (before.count("(") > before.count(")")):
                continue
            last = before.split()[-1].lower()
            if last in JOINS or re.fullmatch(rf"{ing.NUM}", last):
                continue
            cuts.append(m.start())
        for a, b in zip(cuts, cuts[1:] + [len(chunk)]):
            keep = ""
            for piece in re.split(r"\s*[,;]\s*(?![^(]*\))", chunk[a:b]):
                # after a comma: 'chopped' describes it, anything else is the next ingredient
                if keep and re.match(rf"(?:{ing.ADVERBS}|{ing.PREP}|to taste|to serve|for |optional|plus|or |skin|bone|cut|at room|cold|warm|hot\b(?! sauce)|chilled|room temp|cooked|uncooked|dry\b|very|into|washed|ideally|preferably)", piece, re.I):
                    keep += f", {piece}"
                else:
                    out.append(keep)
                    keep = piece
            out.append(keep)
    lines = []
    for x in out:
        # 'paprika salt & pepper': the seasoning is its own ingredient
        m = re.search(r"^(.*?\w)\s+((?:(?:salt|s)\s*(?:&|and|\+)\s*(?:black )?(?:pepper|p)|(?:salt|pepper) to taste)\b.*)$", x, re.I)
        parts = [m.group(1), m.group(2)] if m and not re.search(r"\b(?:tsp|tbsp|of|sea|with|and|pinch)$", m.group(1), re.I) else [x]
        for p in parts:
            p = re.sub(r"^(?:and|&|\+)\s+", "", _plain(p).rstrip("."))
            if p and not CHATTER.match(p):
                lines.append(importer._heading(p))
    return lines


def _split_steps(s):
    if NUMBERED.search(s):
        parts = NUMBERED.split(s)
    else:
        parts = s.splitlines()
        if len([p for p in parts if p.strip()]) <= 1:
            parts = re.split(r"(?<=[.!])\s+(?=[A-Z])", s)
    out = []
    for p in parts:
        p = _plain(re.sub(r"\s*\n\s*", " ", p))
        p = re.sub(r"(?<=[.!])\s+(?:enjoy|save this|follow (?:me|for)|bon app[eé]tit)\b[^.]*[.!]*$", "", p, flags=re.I)
        if re.search(r"\w{2}", p) and not CHATTER.match(p):
            out.append(p)
    return out


def _name(s):
    for line in re.split(r"[\n|]|(?<=[.!?])\s", s):
        line = re.sub(r"\b(?:the\s+)?(?:full\s+)?recipe\s*(?:is\s+)?(?:below|👇)?\s*$|\s+you(?:['’]ll| will)? need$", "", _plain(line), flags=re.I).strip(" .!-–:,")
        if len(line) > 2:
            return line if len(line) <= 80 else line[:80].rsplit(" ", 1)[0]
    return ""


def read_caption(caption):
    """Name, ingredients and steps from a caption, as far as they're there."""
    caption = importer.html.unescape(caption).replace("\r", "")
    whole = caption.strip()
    s = re.sub(r"(?<!\w)#[\w-]+", " ", caption)
    macros, s = _macros(s)
    m = SERVES.search(s)
    serves = int(m.group(1) or m.group(2)) if m else None
    if m:
        s = s[:m.start()] + " " + s[m.end():]

    hi = HEAD_I.search(s) or HEAD_I2.search(s)
    start = hi.end() if hi else None
    if start is None:
        # No heading. Three amounts or more is a list of ingredients.
        amounts = [q for q in QTY.finditer(s) if re.match(r"[A-Za-z]", s[q.end():q.end() + 1]) and
                   not re.match(r"(?:min|hour|hr|sec|day|ingredient|step|way|x\b|k\b|°|degrees|c\b)", s[q.end():], re.I) and
                   not NUMBERED.match(s, q.start())]
        if len(amounts) >= 3:
            start = amounts[0].start()
    rest = s[start or 0:]
    hm = HEAD_M.search(rest) or HEAD_M2.search(rest)
    end, steps_at = (hm.start(), hm.end()) if hm else (None, None)
    if end is None:
        for rx in (NUMBERED, DOING):
            m = rx.search(rest)
            if m and (start is not None or rx is NUMBERED):
                end = steps_at = m.start()
                break
    if start is None:
        before, ings = s[:hm.start()] if hm else s[:end] if end is not None else s, []
    else:
        before, ings = s[:hi.start() if hi else start], _split_ingredients(rest[:end])
    steps = _split_steps(rest[steps_at:]) if steps_at is not None else []

    out = {"name": _name(before) or _name(s[:80]), "description": "", "servings": serves, "prep_min": 0, "cook_min": 0,
           "ingredients": "\n".join(ings), "steps": "\n".join(steps), "notes": "", "source": "", "photo_url": "",
           "words": [t.lower() for t in re.findall(r"#([\w-]+)", caption)], "warning": "", **macros}
    if not ings:
        out["warning"] = ("The caption doesn't list the ingredients, so they're probably only in the video. "
                          "The name, picture and link are filled in for you to add the rest.")
    elif not steps:
        out["warning"] = "The caption lists the ingredients but not the method, so that's probably only in the video."
    else:
        out["warning"] = "This was split up from a TikTok caption, so give the ingredients a proper look."
    if (not ings or not steps) and whole:
        out["notes"] = f"Caption: {_plain(whole)}"
    return out
