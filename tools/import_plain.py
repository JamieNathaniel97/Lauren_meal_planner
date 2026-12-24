"""Read two smaller sources into the importer's common format:

- the public-domain Markdown collections (Public Domain Recipes and
  based.cooking, both released under the Unlicense)
- MedlinePlus healthy recipes (US National Library of Medicine, public domain)
- recipes written out by hand: howtocook_en.md (translated from HowToCook, Unlicense)

    python tools/import_plain.py raw/public-domain-recipes/repo raw/based.cooking/repo raw/medlineplus
"""

import collections
import html
import json
import re
import sys
from pathlib import Path
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from import_common import slugify  # noqa: E402
from import_wikibooks import MEALS, NOT_DESSERT, SKIP_TITLE, TITLE_CUISINE, place_recipe  # noqa: E402
from recipe_text import SOMEONE_ELSES, TITLE_FIXES, british, estimate_times, parse_line, parse_minutes, plain_numbers, tell_waiting_apart, tidy_minutes, clean_steps  # noqa: E402

PD = {"name": "Public Domain Recipes", "licence": "Public domain (Unlicense)"}
BC = {"name": "based.cooking", "licence": "Public domain (Unlicense)"}
MP = {"name": "MedlinePlus", "licence": "Public domain", "author": "National Library of Medicine"}

TAG_CUISINE = {"italian": "Italian", "american": "American", "mexican": "Mexican", "french": "French", "indian": "Indian",
               "russian": "Russian", "spanish": "Spanish", "greek": "Greek", "german": "German", "british": "British", "english": "British",
               "irish": "Irish", "chinese": "Chinese", "japanese": "Japanese", "korean": "Korean", "thai": "Thai", "vietnamese": "Vietnamese",
               "turkish": "Turkish", "polish": "Polish", "hungarian": "Hungarian", "romanian": "Romanian", "swedish": "Swedish",
               "dutch": "Dutch", "belgian": "Belgian", "swiss": "Swiss", "portuguese": "Portuguese", "brazilian": "Brazilian",
               "peruvian": "Peruvian", "argentinian": "Argentinian", "cajun": "Cajun", "jamaican": "Jamaican", "moroccan": "Moroccan",
               "austrian": "Austrian", "ukrainian": "Ukrainian", "serbian": "Serbian", "croatian": "Croatian", "czech": "Czech",
               "bulgarian": "Bulgarian", "finnish": "Finnish", "norwegian": "Norwegian", "danish": "Danish", "lebanese": "Lebanese",
               "persian": "Persian", "indonesian": "Indonesian", "malaysian": "Malaysian", "filipino": "Filipino", "georgian": "Georgian",
               "mediterranean": "Mediterranean", "asian": "Global", "colombian": "Colombian", "ethiopian": "Ethiopian", "african": "African",
               "maltese": "MT", "australian": "Australian", "sri-lankan": "LK", "nepalese": "NP", "pakistani": "PK"}
SKIP_TAGS = {"drink", "sauce", "spread", "dip-sauce", "condiment", "spice", "dressing", "syrup", "stock", "alcohol", "cocktail", "coffee", "tea", "mead"}


def md_text(s):
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", s)
    s = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"(\*\*|__|`|~~)", "", s)
    s = re.sub(r"(?<!\w)[*_]([^*_]+)[*_](?!\w)", r"\1", s)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"[ \t]+", " ", html.unescape(s)).strip()


def meal_for(name, tags):
    text = " ".join([name] + tags)
    for rx, mt in MEALS:
        if re.search(rx, text, re.I) and not (mt == ["dessert"] and NOT_DESSERT.search(name)):
            return mt
    return ["dinner", "lunch"]


def common(src, sid, name, desc, tags, lines, steps, prep, cook, servings, info, cuisine=None, notes=()):
    parsed = []
    for t in lines:
        l = parse_line(t)
        l.update(size=None, role=None, part="")
        parsed.append(l)
    steps = clean_steps(steps)
    ep, ec, ew = estimate_times(steps, len(parsed))
    est = prep is None and cook is None
    if est:
        prep, cook, wait = max(ep, 5), ec, ew
    else:
        prep = ep if prep is None else prep
        cook = ec if cook is None else cook
        prep, cook, wait = tell_waiting_apart(prep, cook, 0, (ep, ec, ew))
        if not wait and cook >= 240 and ec < cook / 3:               # their "cook time" includes chilling, rising or resting
            wait, cook = cook - ec, ec
        elif not wait and prep >= 240 and ep < prep / 3:             # ... or their "prep time" does ("30 min + 15 h")
            wait, prep = prep - ep, ep
    meal = meal_for(name, tags)
    if "dessert" in tags or "sweet" in tags:
        meal = ["dessert"]
    cuisine = cuisine or next((TAG_CUISINE[t] for t in tags if t in TAG_CUISINE and t not in ("asian", "mediterranean")), None) or \
        next((c for rx, c in TITLE_CUISINE if re.search(rx, name, re.I)), None) or next((TAG_CUISINE[t] for t in tags if t in TAG_CUISINE), "International")
    origin = "" if cuisine in ("International", "Global", "MT", "LK", "NP", "PK", "African") else cuisine
    if cuisine in ("International", "Global", "American"):
        cuisine, origin = place_recipe(name, desc) or (cuisine, origin)
    return {
        "srcId": sid, "source": src, "name": name, "description": desc, "origin": origin,
        "cuisineRaw": cuisine, "category": "soup" if "soup" in tags or "soup" in name.lower() else "salad" if "salad" in name.lower() else "",
        "mealTypes": meal, "servings": servings, "targetPerServing": None, "servingsEstimated": servings is None,
        "prepMins": tidy_minutes(prep), "cookMins": tidy_minutes(cook), "waitMins": tidy_minutes(wait) if wait else 0, "timesEstimated": est,
        "difficulty": "easy" if len(parsed) <= 9 and len(steps) <= 7 else "medium", "spice": None,
        "steps": steps, "toolText": " ".join(steps), "tags": [t for t in tags if t in ("quick", "soup", "stew", "salad", "baking", "curry", "pasta", "breakfast")][:3],
        "lines": parsed, "ratio": "weight", "photo": None, "commonsFile": None, "source_info": info, "srcGF": False, "srcDiets": None,
    }


def load_markdown(repo, source, url_base, src):
    repo = Path(repo)
    if "released into the public domain" not in (repo / "LICENSE.md").read_text(encoding="utf-8"):
        raise SystemExit(f"Unexpected licence in {repo}")
    out, skipped = [], []
    for f in sorted((repo / "content").glob("*.md")):
        if f.name.startswith("_"):
            continue
        t = f.read_text(encoding="utf-8")
        m = re.match(r"(?s)^---\n(.*?)\n---\n(.*)$", t.replace("\r\n", "\n"))
        if not m:
            skipped.append((f.stem, "no header"))
            continue
        head, body = m.groups()
        if SOMEONE_ELSES.search(body):
            skipped.append((f.stem, "adapted from a commercial book, website or channel"))
            continue
        name = (re.search(r"(?m)^title:\s*[\"']?(.*?)[\"']?\s*$", head) or [None, f.stem])[1]
        name = TITLE_FIXES.get(name.strip(), name)
        tl = re.search(r"(?s)^tags:\s*(\[.*?\]|(?:\n\s*-.*)+)", head, re.M)
        tags = [x.strip().lower() for x in re.findall(r"[\w -]+", tl.group(1)) if x.strip(" -")] if tl else []
        if set(tags) & SKIP_TAGS or SKIP_TITLE.search(name):
            skipped.append((f.stem, "a drink, sauce or other component, not a meal"))
            continue
        author = (re.search(r"(?m)^author:\s*[\"']?(.*?)[\"']?\s*$", head) or [None, ""])[1]
        prep = parse_minutes((re.search(r"(?i)prep(?:aration)? time:?\**\s*(.*)", body) or [None, ""])[1])
        cook = parse_minutes((re.search(r"(?i)cook(?:ing)? time:?\**\s*(.*)", body) or [None, ""])[1])
        sm = re.search(r"(?i)servings?:?\**\s*(?:about |approx\.? |~)?(\d+)\s*(?:(?:-|–|to)\s*(\d+))?\s*(\w*)", plain_numbers(body))
        servings = None
        if sm and not re.match(r"(?i)cookie|piece|slice|ball|ml|g$|cup|loaf|loaves|pancake|bun|roll", sm.group(3) or ""):
            servings = round((int(sm.group(1)) + int(sm.group(2) or sm.group(1))) / 2)
            servings = servings if 1 <= servings <= 40 else None
        parts = re.split(r"(?m)^#{1,4}\s*(.*?)\s*#*\s*$", body)
        intro = parts[0]
        lines, steps, mode = [], [], None
        for head2, text in zip(parts[1::2], parts[2::2]):
            h = head2.lower()
            if "ingredient" in h:
                mode = "ing"
            elif re.search(r"direction|method|instruction|preparation|step|procedure|cooking", h):
                mode = "steps"
            elif re.search(r"contribut|note|tip|variation|source|credit|storage|nutrition|equipment|tools|alternativ|serving|served|addend|faq", h):
                mode = None
            items, goes_on = [], None              # goes_on: a plain line now would carry on the item ("list") or paragraph ("text") above it
            for line in text.splitlines():
                im = re.match(r"^(\s*)(?:[-*+]|\d+[.)])\s+(.*)$", line)
                if im:
                    if len(im.group(1)) >= 2 and items and mode == "steps":
                        items[-1] += ("" if items[-1].endswith((".", ":", "!")) else ".") + " " + im.group(2)
                    else:
                        items.append(im.group(2))
                    goes_on = "list"
                elif not line.strip():
                    goes_on = None
                elif line.strip().startswith(("!", "#", "|")):
                    goes_on = None
                elif items and (line.startswith("  ") or goes_on == "list" or (goes_on == "text" and not re.search(r"[.!?:]$", items[-1]))):
                    items[-1] += " " + line.strip()
                elif mode == "steps":
                    items.append(line.strip())
                    goes_on = "text"
            items = [md_text(i) for i in items if md_text(i)]
            if mode == "ing":
                lines += [i for i in items if not i.endswith(":")]
            elif mode == "steps":
                steps += items
        if not lines or not steps:
            skipped.append((f.stem, "no ingredient list" if not lines else "no method"))
            continue
        desc = ""
        for para in re.split(r"\n\s*\n", intro):
            para = md_text(para.replace("\n", " "))
            if len(para) > 20 and not re.search(r"(?i)prep time|cook time|servings", para) and not para.startswith(("-", "*")):
                for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", para):
                    if len(desc) + len(s) > 240 or re.search(r"\bI\b|\bmy\b|https?:|\bme\b", s):
                        break
                    desc = (desc + " " + s).strip()
                break
        out.append(common(src, f.stem, name.strip(), desc, tags, lines, steps, prep, cook, servings,
                          {**source, "url": url_base + f.stem, "author": author or source["name"]}))
    return out, skipped


def load_medline(folder):
    out, skipped, seen = [], [], set()
    for f in sorted(Path(folder).glob("pages*.json")):
        for p in json.loads(f.read_text(encoding="utf-8")):
            t = p["html"]
            if p["url"] in seen or not t:
                continue
            seen.add(p["url"])
            slug = p["url"].rstrip("/").split("/")[-1]
            art = t[t.find("<article"):t.find("</article>")]
            nm = re.search(r"(?s)<h1>(.*?)</h1>", art)
            if not nm:
                skipped.append((slug, "no recipe on the page"))
                continue
            name = md_text(nm.group(1))
            text_of = lambda x: md_text(re.sub(r"\s+", " ", x))
            ing = re.search(r"(?s)<h3>\s*Ingredients.*?</h3>(.*?)</section>", art)
            dirs = re.search(r"(?s)<h3>\s*Directions.*?</h3>(.*?)</section>", art)
            if not ing or not dirs:
                skipped.append((slug, "no ingredient list or method"))
                continue
            cats = sorted({c.rstrip("/").split("/")[-1] for c in p["cats"]})
            if "drinks" in cats or ("dips-salsas-and-sauces" in cats and re.search(r"sauce|dressing", name, re.I)) or SKIP_TITLE.search(name):
                skipped.append((slug, "a drink, sauce or other component, not a meal"))
                continue
            lines = [text_of(x) for x in re.findall(r"(?s)<li>(.*?)</li>", ing.group(1))]
            block = re.split(r"(?i)<p>\s*(?:<[^>]+>\s*)*notes?\b", dirs.group(1))[0]
            steps = [text_of(x) for x in re.findall(r"(?s)<li>(.*?)</li>", block)]
            steps = [s for s in steps if not re.fullmatch(r"(?i)wash hands with soap and water\.?", s)]
            info = lambda k: (re.search(rf"(?i)<strong>{k}:?</strong>\s*:?\s*([^<]*)", art) or [None, ""])[1].strip()
            sv = re.search(r"\d+", info("Number of Servings"))
            dm = re.search(r'(?s)<div class="recipe-info">.*?</section>\s*<section><div class="mp-content">(.*?)</div>', art)
            desc = text_of(dm.group(1)) if dm else ""
            tags = [{"soups": "soup", "salads": "salad", "side-dishes": "side dish", "desserts": "dessert", "breads": "bread", "snacks": "snack",
                     "dinner": "dinner", "lunch": "lunch", "breakfast": "breakfast"}.get(c, "") for c in cats]
            r = common("medlineplus", slug, name, desc if len(desc) < 260 else "", [x for x in tags if x], lines, steps,
                       parse_minutes(info("Prep time")), parse_minutes(info("Cook time")), int(sv.group(0)) if sv else None,
                       {**MP, "url": p["url"]}, cuisine=next((c for rx, c in TITLE_CUISINE if re.search(rx, name, re.I)), "American"))
            if "breakfast" in cats:
                r["mealTypes"] = ["breakfast"]
            elif "desserts" in cats:
                r["mealTypes"] = ["dessert"]
            elif "dinner" in cats:
                r["mealTypes"] = ["dinner", "lunch"]
            elif "lunch" in cats:
                r["mealTypes"] = ["lunch"]
            elif "side-dishes" in cats or "breads" in cats:
                r["mealTypes"] = ["side"]
            elif "snacks" in cats or "dips-salsas-and-sauces" in cats:
                r["mealTypes"] = ["snack"]
            if r["cuisineRaw"] == "American":
                r["origin"] = "United States"
            r["srcGF"] = "gluten-sensitive" in cats
            out.append(r)
    return out, skipped


HTC = {"name": "HowToCook", "licence": "Public domain (Unlicense)", "author": "HowToCook contributors; translated and adapted"}
OWN = {"name": "Written for this app", "licence": "CC BY-SA 4.0", "url": "", "author": ""}


def load_written(path, source, cuisine=None):
    """Recipes written out in one Markdown file (howtocook_en.md, our_recipes.md):
    # Name / from: page or cuisine | serves N | preparing+cooking+waiting | meals [| place] / > description / - ingredients / 1. steps."""
    out = []
    for block in re.split(r"(?m)^# ", Path(path).read_text(encoding="utf-8"))[1:]:
        rows = [x.strip() for x in block.splitlines() if x.strip()]
        name, head = rows[0], [x.strip() for x in rows[1].split(":", 1)[1].split("|")]
        mins = [int(x) for x in head[2].split("+")] + [0]
        desc = " ".join(x[1:].strip() for x in rows if x.startswith(">"))
        lines, steps = [x[2:].strip() for x in rows if x.startswith("- ")], [re.sub(r"^\d+\.\s*", "", x) for x in rows if re.match(r"\d+\. ", x)]
        if not (name and lines and steps and len(rows) == 2 + sum(x.startswith(">") for x in rows) + len(lines) + len(steps)):
            raise SystemExit(f"{path}: can't read '{name}'")
        info = {**HTC, "url": "https://github.com/Anduin2017/HowToCook/blob/master/dishes/" + quote(head[0] + ".md")} if source == "howtocook" else dict(OWN)
        r = common(source, slugify(name), name, desc, [], lines, steps, mins[0], mins[1], int(head[1].split()[-1]), info, cuisine=cuisine or head[0])
        r.update(prepMins=mins[0], cookMins=mins[1], waitMins=mins[2], timesEstimated=False, mealTypes=[x.strip() for x in head[3].split(",")], origin=head[4] if len(head) > 4 else "China" if cuisine == "Chinese" else head[0])
        r["category"] = "soup" if re.search(r"\b(?:soup|broth|congee)\b", name, re.I) else r["category"]
        out.append(r)
    return out


def load_plain(pdr, based, medline):
    out, skipped = [], []
    seen = set()
    for repo, source, base, src in ((pdr, PD, "https://publicdomainrecipes.com/", "pdr"), (based, BC, "https://based.cooking/", "pdr")):
        recs, sk = load_markdown(repo, source, base, src)
        out += [r for r in recs if r["srcId"] not in seen]
        skipped += [s for s in sk if s[0] not in seen]
        seen |= {r["srcId"] for r in recs} | {s[0] for s in sk}
    recs, sk = load_medline(medline)
    return out, skipped, recs, sk


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    a, sa, b, sb = load_plain(*sys.argv[1:4])
    for label, recs, sk in (("public domain", a, sa), ("MedlinePlus", b, sb)):
        print(f"{label}: {len(recs)} recipes, {len(sk)} skipped:", collections.Counter(w for _, w in sk).most_common())
        print("  cuisines:", collections.Counter(r["cuisineRaw"] for r in recs).most_common(12))
        print("  times given:", sum(not r["timesEstimated"] for r in recs), " servings given:", sum(not r["servingsEstimated"] for r in recs))
