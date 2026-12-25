"""Import the downloaded recipe sources into the app's recipe batches.

    python tools/import_all.py raw

`raw` holds one folder per source (README, "Importing recipes", says how to get them):
  forkrecipe/repo, unitools/repo            curated datasets, matched with Matcher
  wikibooks/pages.json, medlineplus/,       ordinary recipe text, matched word by word with
  public-domain-recipes/repo,               the stricter StrictMatcher; a recipe with anything
  based.cooking/repo                        uncertain in it is left out

Writes:
  data/ingredients.json            existing ingredients + new master ones
  data/recipes/<source>-NN.json    imported recipes (~100 per file), and their
  data/steps/<source>-NN.json      method steps
  data/recipes/index.json          batch list (our own batch-01 first)
  tools/import_report.md           what was imported, converted and rejected

Re-running is safe: imported batch files are rebuilt from scratch, and our
own batches (batch-NN.json) are never touched. Diet tags, allergens and
nutrition are not stored; the app works them out from the ingredients.
"""

import collections
import json
import os
import re
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from import_common import (ROOT, BY_NUMBER, EACH_BY_AISLE, LIQUIDS, STOCK_CUBES, Matcher, cooked_in_fat, diet_facts, dried_beans, fit_servings, frying_note, grams_for,
                           guess_cost, infer_tools, load_ingredients, make_free_version,
                           mild_chilli, name_key, recipe_kcal_per_portion, safety_issue, slugify, spice_level, stock_line, tidy_grams)
from import_common import TOOLS, add_groups, add_weights
from ingnorm import norm
import import_forkrecipe
import import_plain
import import_unitools
import import_wikibooks
from convert_text import PREFIX, convert_text, only_an_extra, right_form
from recipe_text import estimate_times, parse_line, tell_waiting_apart, tidy_minutes
from safety_scan import scan_recipe
from strict_match import StrictMatcher, canon, load_extra
from text_safety import FIXES, apply_fixes, drop_chat, make_text_safe

DATA = ROOT / "data"
BATCH_SIZE = 100
# source -> batch file prefix, in the order they're listed
OLD_SOURCES = {"unitools": "unitools", "forkrecipe": "fork"}
NEW_SOURCES = {"wikibooks": "wikibooks", "pdr": "publicdomain", "medlineplus": "medline", "howtocook": "howtocook", "own": "ours"}
PREFIXES = {**OLD_SOURCES, **NEW_SOURCES}

# recipe id -> photo (url, credit, licence, via), each one looked at and matched to its dish by hand
PHOTOS = json.loads((TOOLS / "photos.json").read_text(encoding="utf-8")) if (TOOLS / "photos.json").exists() else {}

# ---- cuisines: source label or country code -> our cuisine id
CUISINE = {}
for ids, cid in [
    ("Chinese Taiwanese CN TW Cantonese Sichuan HK", "chinese"),
    ("Italian Italian-American IT MT", "italian"),
    ("Mexican MX", "mexican"),
    ("Indian South-Indian PK BD NP LK BT MV IN", "indian"),
    ("Thai TH", "thai"), ("Japanese JP", "japanese"), ("Korean Korean-American KR", "korean"),
    ("Vietnamese VN", "vietnamese"),
    ("Middle-Eastern Lebanese Levantine Persian Israeli Syrian Iraqi Jordanian Palestinian Yemeni Saudi Emirati "
     "Kuwaiti Omani Armenian Azerbaijani LB IL IR SY IQ JO YE SA AE KW OM AM AZ", "middle-eastern"),
    ("Greek Cypriot GR CY", "greek"), ("Spanish ES", "spanish"), ("French French-Creole FR LU", "french"),
    ("Turkish TR", "turkish"),
    ("Caribbean Jamaican Cuban Dominican Trinidadian Puerto-Rican Haitian CU JM DO TT", "caribbean"),
    ("Moroccan Egyptian Tunisian Algerian Libyan North-African Sudanese MA EG TN DZ SD", "north-african"),
    ("American Asian-American Southern Cajun Creole Hawaiian US CA", "american"),
    ("British Irish English Scottish Welsh GB IE", "british"),
    ("Peruvian Brazilian Argentine Argentinian Colombian Chilean Venezuelan Latin-American Bolivian Ecuadorian "
     "Uruguayan Guatemalan Honduran Nicaraguan Panamanian Paraguayan Costa-Rican Salvadoran Mexican-(Jalisco) "
     "PE BR AR CO CL VE BO EC UY GT HN NI PA PY CR", "latin-american"),
    ("Russian Polish Ukrainian Hungarian Georgian Eastern-European Czech Slovak Romanian Bulgarian Serbian "
     "Croatian Bosnian Slovenian Macedonian Albanian Montenegrin Kosovar Moldovan Belarusian Lithuanian Latvian "
     "Estonian RU PL UA HU GE CZ SK RO BG RS HR BA SI MK AL ME XK MD BY LT LV EE", "eastern-european"),
    ("German Austrian Swiss Dutch Belgian Scandinavian Swedish Danish Norwegian Finnish Icelandic Portuguese "
     "Mediterranean Ancient-Roman Medieval-European Continental European Alsatian DE AT CH NL BE SE DK NO FI IS PT",
     "european"),
    ("Ethiopian Nigerian West-African South-African Ghanaian Senegalese Kenyan Tanzanian Ugandan Cameroonian "
     "Ivorian Congolese Malian Mozambican Malagasy Zimbabwean African ET NG GH SN ZA KE TZ UG CM CI CD ML MZ MG ZW",
     "african"),
    ("Indonesian Malaysian Filipino Singaporean Burmese Khmer Cambodian Lao Laotian Southeast-Asian ID MY PH SG MM KH LA",
     "southeast-asian"),
    ("Uzbek Kazakh Kyrgyz Tajik Turkmen Afghan Mongolian Central-Asian UZ KZ KG TJ TM AF MN", "central-asian"),
    ("Global Universal International Australian AU NZ", "international"),
]:
    for key in ids.split():
        CUISINE[key.replace("-", " ").lower()] = cid


def cuisine_for(raw):
    key = raw.strip().lower()
    return CUISINE.get(key) or CUISINE.get(key.split(" (")[0]) or "international"


# ---- units
DENSITY = {"plain-flour": .53, "gf-flour": .55, "strong-flour": .53, "sugar": .85, "brown-sugar": .9,
           "icing-sugar": .5, "long-grain-rice": .8, "basmati-rice": .8, "short-grain-rice": .85,
           "jasmine-rice": .8, "arborio-rice": .85, "porridge-oats": .4, "gf-oats": .4, "breadcrumbs": .45,
           "cheddar": .45, "parmesan": .4, "pecorino": .4, "coconut": .35, "cocoa": .45, "almonds": .6,
           "walnuts": .5, "peanuts": .6, "cashews": .6, "quinoa": .75, "red-lentils": .8, "lentils-brown": .8,
           "chickpeas": .65, "black-beans": .7, "peas-frozen": .6, "sweetcorn": .65, "spinach": .12,
           "coriander": .06, "parsley": .06, "basil": .06, "mint": .06, "dill": .06, "berries": .6,
           "raisins": .65, "polenta": .7, "masa-harina": .5, "cornflour": .55, "butter": .95, "tomato": .7,
           "rice-flour": .6, "potato-starch": .65, "tapioca-starch": .52, "urad-dal": .8, "chana-dal": .8, "toor-dal": .8, "moong-dal": .8, "black-treacle": 1.4, "mushrooms": .3, "white-cabbage": .4, "kale": .1,
           "cottage-cheese": .9, "feta": .6, "mozzarella": .5, "dried-pasta": .45, "yellow-split-peas": .8,
           "white-beans": .7, "coconut-milk": 1, "vegetable-oil": .92, "olive-oil": .92, "honey": 1.4,
           "golden-syrup": 1.4, "maple-syrup": 1.3}
LIQUID_AISLES = {"drinks"}


def to_grams(qty, unit, ing):
    if unit == "cup":
        dens = DENSITY.get(ing["id"], 1.0 if ing["aisle"] in LIQUID_AISLES or ing["aisle"] == "spices-sauces" else 0.6)
        return qty * 240 * dens
    if unit == "lb":
        return qty * 454
    if unit == "oz":
        return qty * 28.35
    if unit == "stick":
        return qty * (113 if ing["id"] in ("butter", "margarine") else 40)
    return None


FRYING = re.compile(r"fry|frying|deep.?fry|for the oil|shallow", re.I)
GARNISH = re.compile(r"\b(to serve|for serving|serving|garnish|optional|to finish|for dusting|dusting|for sprinkling)\b", re.I)
FAT_IDS = {"vegetable-oil", "olive-oil", "coconut-oil", "lard", "animal-fat", "ghee", "sesame-oil", "pork-fat"}


# Dry food that takes up water as it cooks, so a 300 g portion holds about 100 g of it.
SWELLS = re.compile(r"rice$|^(?:dried-(?!fruit|chill|tomato|mushroom|apricot|dill|oreg|mint|herb).*|spaghetti|.*pasta|.*noodles|.*lentils.*|.*split-peas|.*-dal|soybeans|.*flour.*|polenta|masarepa|masa-harina|farro|barley|bulgur|couscous|quinoa|millet|buckwheat|soba|oats|gf-oats|porridge-oats|semolina|glass-noodles)$")
SWELLED = re.compile(r"\bcooked\b|\btinned\b|\bcanned\b|\bfresh\b|\bsoaked\b", re.I)
SPOONED = re.compile(r"congee|porridge|polenta|khichdi|khichuri|grits|jook|puls\b|kanji|upma|soup|pudding", re.I)


def is_extra(raw, note, name=""):
    """Can the dish be made without this line? "Olive oil, plus more to finish" and "lemon (half juiced, half for serving)" are needed."""
    return any(GARNISH.search(only_an_extra(x)) for x in (raw, note or ""))


def primary_allergens(ids, ing_by_id):
    return [a for i in ids for a in ing_by_id[i]["allergens"]]


def primary_flags(ids, ing_by_id):
    return [f for i in ids for f in ing_by_id[i]["flags"]]


# The older sources are matched with a shorter food list, where star anise was fennel seeds and caraway was cumin.
# The longer list's reading is used instead, except where the shorter one is the better guess.
FINER = {}
KEEP = {("farro", "wholemeal-flour"), ("soybeans", "edamame"), ("prunes", "umeboshi"), ("fenugreek-leaves", "fenugreek-seeds"), ("gochujang", "chilli-flakes"),
        ("brown-sugar", "palm-sugar"), ("red-pepper", "dried-chillies"), ("chicken-thighs", "soup-bones"), ("turnip", "pickled-mustard")}


READ_BY_HAND = {"Saffron-stained rice and dried barberries (zereshk)": ["barberries"]}      # the rice comes out of the pot


def match_line(l, matcher, ing_by_id):
    """Ids of the foods in a line of the older sources."""
    raw = l["raw"].strip()
    if raw in READ_BY_HAND:
        return list(READ_BY_HAND[raw])
    ids = matcher.match(raw)
    if not ids or not FINER:
        return ids
    got, problem, _ = FINER["matcher"].match(raw)
    if got and not problem:
        for k, new in enumerate(got if len(got) == len(ids) else got[:1]):
            if new not in ids and (ids[k], new) not in KEEP:
                ids[k] = new
    ids[0] = right_form(ing_by_id[ids[0]], {"text": f"{raw}, {l['note']}".strip(", "), "raw": raw, "qty": l["qty"], "unit": l["unit"]}, raw, ing_by_id)["id"]
    return ids


# "(4 cloves)", "(whole, 3-4 pieces)", "(3-4)": the source's own count is better than one worked out from its proportions.
COUNT_IN_BRACKETS = re.compile(r"\((?:[a-z ]+, )?(?:about )?(\d+)(?: ?[-–] ?(\d+))?(?: (?:cloves?|pieces?|pods?|sticks?|leaves))?(?: minimum)?\)", re.I)


def build_lines(src, matcher, ing_by_id, added_each):
    """Convert source lines. Returns (lines, None) or (None, reason)."""
    lines, notes_estimated = [], False
    parts_total = dry = water = stock = 0.0
    for l in src["lines"]:
        if l["unit"] == "parts" and l["qty"]:
            ids = match_line(l, matcher, ing_by_id)
            if ids and ids[0] == "water":
                water += l["qty"]
            elif ids and ids[0] in STOCK_CUBES:
                stock += l["qty"]
            elif not (ids and ids[0] in FAT_IDS and FRYING.search(l["raw"])):
                parts_total += l["qty"]
                dry += l["qty"] if ids and SWELLS.search(ids[0]) and not SWELLED.search(l["raw"]) else 0
    scale = None
    if parts_total:
        servings = src["servings"] or 4
        target = src["targetPerServing"] or 300
        if dry and water + stock >= 3.5 * dry and SPOONED.search(src["name"]):
            parts_total, target = parts_total + water + stock, max(target, 400)      # the water stays in a porridge
        elif dry and stock >= 1.5 * dry:
            parts_total += 1.3 * dry              # 100 g of dry rice or beans is 230 g on the plate: a risotto's stock is in the rice
        else:
            parts_total += 1.3 * dry + stock
        scale = servings * target / parts_total
        notes_estimated = True
        # A line that states its real weight ("pork shoulder, 2 kg") anchors the scale.
        for l in src["lines"]:
            m = re.search(r"(?<!per )\b(\d+(?:\.\d+)?)\s*(?:[-–]|to)?\s*(\d+(?:\.\d+)?)?\s*(kg|g)\b", l["raw"])
            if l["unit"] == "parts" and l["qty"] and m and not re.search(r"\beach\b|\bper\b", l["raw"]):
                w = (float(m.group(1)) + float(m.group(2) or m.group(1))) / 2 * (1000 if m.group(3) == "kg" else 1)
                if w >= 100:
                    scale = w / l["qty"]
                    break
            elif l["unit"] == "parts" and l["qty"] and re.match(r"whole chicken\b", l["raw"], re.I):
                scale = 1500 / l["qty"]           # one bird
                break

    for l in src["lines"]:
        raw = l["raw"].strip()
        if not raw:
            continue
        ids = match_line(l, matcher, ing_by_id)
        if not ids:
            return None, f"unmatched ingredient: {raw}"
        if ids[0] == "gochujang" and cuisine_for(src["cuisineRaw"]) == "turkish":
            ids[0] = "red-pepper-paste"           # elsewhere "red pepper paste" is taken to be gochujang, which can contain wheat
        note_main = re.split(r";|\bor\b|\bworks\b|\binstead\b", l["note"] or "")[0]
        issue = safety_issue(raw, ids, ing_by_id) or (safety_issue(note_main, ids, ing_by_id) if note_main.strip() else None)
        if issue:
            return None, f"safety check ({issue}): {raw}"
        # An alternative that isn't gluten- and nut-free ("sunflower or peanut oil"): say so.
        warn = []
        alt_text = " ".join(re.findall(r"\bor\b(.*)", raw.lower() + " ; " + (l["note"] or "").lower()))
        if re.search(r"peanut|groundnut|\bnuts?\b|almond|walnut|hazelnut|cashew|pistachio|pecan|pine ?nut", alt_text) \
                and not ({"nuts", "peanuts"} & set(primary_allergens(ids, ing_by_id))) \
                and "pine-nut" not in primary_flags(ids, ing_by_id):
            warn.append("the source also suggests a nut option; use the first one")
        if re.search(r"\bwheat|\bflour\b|barley|\brye\b|\bmalt|soy sauce|beer|\bbread|pasta|noodle", alt_text) \
                and "gluten" not in primary_flags(ids, ing_by_id) \
                and not any(ing_by_id[i].get("checkLabel") for i in ids) \
                and not re.search(r"gluten.free|rice|corn|chickpea|buckwheat|potato|tapioca|teff|soy flour", alt_text) \
                and "water" not in ids:
            warn.append("the source also suggests a gluten option; use the first one")
        unit, qty = l["unit"], l["qty"]
        if isinstance(unit, str) and unit.startswith("?"):
            return None, f"unknown unit '{unit[1:]}' for {raw}"
        primary = ing_by_id[ids[0]]
        line = {"id": primary["id"]}
        share = len(ids) if len(ids) > 1 and qty and re.search(r"\bequal (?:parts|amounts)\b", raw, re.I) else 1      # "black pepper, garlic powder, cayenne (equal parts)"
        if unit == "parts":
            g = (qty or 0) * scale / share
            qty, unit = tidy_grams(g, primary) if g else (None, None)
        elif unit == "stick" and primary["id"] not in ("butter", "margarine"):
            unit = "each"                         # a cinnamon stick
        elif unit in ("cup", "lb", "oz", "stick"):
            qty, unit = tidy_grams(to_grams(qty, unit, primary), primary)
        elif unit == "g" and qty and src["source"] == "forkrecipe" and (qty <= 30 or primary["id"] in LIQUIDS):
            qty, unit = tidy_grams(qty, primary)     # "6 g garlic" -> "1 clove", "120 g vinegar" -> "120 ml"
        if primary["id"] == "yeast" and unit == "g" and qty and re.search(r"\bfresh\b|\bcompressed\b|\blive\b", f"{raw} {l['note']}", re.I):
            raw, l = "yeast", dict(l, note=f"or {qty:g} g fresh yeast")
            qty = round(qty / 3) or 1
        if qty is not None and unit == "each" and l["unit"] == "each":
            # "Pork knuckle, about 1 kg each" / "pork shoulder, 2–3 kg": use the stated weight.
            m = re.search(r"(?<!per )(?<!per)\b(\d+(?:[.,]\d+)?)\s*(?:[-–]|to)?\s*(\d+(?:[.,]\d+)?)?\s*(kg|g|lbs?)\b(\s*each)?",
                          f"{raw} {l['note']}")
            if m and primary["aisle"] in ("meat-fish", "fruit-veg", "bakery"):
                lo_w = float(m.group(1).replace(",", "."))
                hi_w = float((m.group(2) or m.group(1)).replace(",", "."))
                per = (lo_w + hi_w) / 2 * {"kg": 1000, "g": 1}.get(m.group(3), 454)
                total = per * qty if (m.group(4) or qty > 1 and per < 1500) else per
                qty, unit = tidy_grams(total, primary) if primary["aisle"] != "meat-fish" else (round(total / 50) * 50 or total, "g")
        if unit == "each" and "clove" in (primary.get("units") or {}):
            if l["unit"] == "each":
                if re.search(r"\bcloves?\b", raw.lower()):
                    unit = "clove"
            elif re.search(r"\bcloves?\b", raw, re.I) or not re.search(r"\b(?:heads?|bulbs?|whole)\b", raw, re.I):       # weighed: 200 g is 40 cloves
                qty, unit = round(qty * primary["units"]["each"] / primary["units"]["clove"]), "clove"
        stated = COUNT_IN_BRACKETS.search(raw)
        if stated and l["unit"] in ("parts", "g") and unit in ("clove", "each", "tsp", "tbsp", "g") and (primary["id"] in BY_NUMBER | {"cloves"} or unit == "clove"):
            qty, unit = float(stated.group(2) or stated.group(1)), "clove" if unit == "clove" else "each"      # "star anise (whole, 3-4 pieces)"
        if primary["id"] in ("black-tea", "green-tea", "coffee") and unit == "g" and re.search(r"\bbrewed\b|\bhot (?:tea|coffee)\b", raw, re.I):
            unit = "ml"
        if primary["id"] == "whole-chicken" and unit == "g" and qty and qty < 800:      # too small for a bird: "whole capon or breasts"
            ids[0] = "chicken-breast" if "breast" in raw.lower() else "chicken-legs"
            primary = ing_by_id[ids[0]]
            line["id"] = primary["id"]
        if qty and unit == "each" and primary["aisle"] == "fruit-veg" and (primary.get("units") or {}).get("each", 0) >= 200 and re.search(r"\blea(?:f|ves)\b", raw, re.I):
            l = dict(l, note="; ".join(x for x in (f"{qty:g} leaves", l["note"]) if x))      # 8 cabbage leaves aren't 8 cabbages
            qty, unit = qty * 40, "g"
        if qty is not None and unit == "each" and "each" not in (primary.get("units") or {}):
            if "clove" in (primary.get("units") or {}):
                unit = "clove"
            elif "sprig" in (primary.get("units") or {}):
                unit = "sprig"
            else:
                guess = EACH_BY_AISLE.get(primary["aisle"], 30)
                primary.setdefault("units", {})["each"] = guess
                added_each[primary["id"]] = guess
        if primary["id"] in STOCK_CUBES and unit in ("ml", "l", "g", "kg") and qty:
            ml = qty * (1000 if unit in ("l", "kg") else 1)
            qty, stock_note = stock_line(ml)
            unit = "each"
            line["note"] = stock_note
        if unit in ("kg", "l") and qty is not None:
            qty, unit = qty * 1000, "g" if unit == "kg" else "ml"
        if qty is not None:
            line["qty"] = round(qty, 2) if isinstance(qty, float) else qty
            line["unit"] = unit
        # Keep the source's wording where our ingredient name is more generic.
        words = raw if norm(raw) != norm(primary["name"]) else "; ".join(b for b in re.findall(r"\(([^()]+)\)", raw) if b.lower() not in primary["name"].lower())      # "Dried chickpeas (never tinned)"
        note = "; ".join(x for x in (words, l["note"]) if x)
        if note and "note" not in line:
            line["note"] = note[:140]
        elif note:
            line["note"] = f"{note[:100]}; {line['note']}"
        if l.get("size") == "large" and line.get("unit") == "each":
            line["note"] = (line.get("note", "") + "; large").strip("; ")
        if warn:
            line["note"] = "; ".join(([line["note"]] if line.get("note") else []) + warn)
        if is_extra(raw, l["note"]):
            line["optional"] = True
        g = grams_for(line.get("qty"), line.get("unit"), primary) or 0
        if primary["id"] in FAT_IDS and (g >= 200 and cooked_in_fat(primary["id"], src["steps"]) or (g >= 80 and (FRYING.search(raw) or FRYING.search(l["note"])))):
            # Frying oil: only part of it ends up in the food.
            line["absorb"] = 0.15
            line["note"] = frying_note(line.get("note"), src["steps"])
        lines.append(line)
        for extra in ids[1:]:
            ex = {"id": extra}
            if share > 1 and l["unit"] == "parts":
                ex["qty"], ex["unit"] = tidy_grams((l["qty"] or 0) * scale / share, ing_by_id[extra])
            if line.get("optional"):
                ex["optional"] = True
            lines.append(ex)
    # Merge "to taste" repeats of the same thing (salt in three steps, etc.).
    merged, seen_taste = [], set()
    for line in lines:
        if "qty" not in line and line["id"] in seen_taste:
            continue
        if "qty" not in line:
            seen_taste.add(line["id"])
        merged.append(line)
    return (merged, notes_estimated), None


# "100 parts pork, 6 parts pepper" compares things by weight, and the smallest parts are only rough.
# In those recipes a strong seasoning stops at this many grams a portion.
STRONG = {"chilli-flakes": 1.5, "chilli-powder": 3, "black-pepper": 2, "white-pepper": 1.5, "paprika": 6, "smoked-paprika": 5, "garlic-granules": 3, "onion-powder": 3, "ground-cumin": 3,
          "ground-coriander": 4, "cinnamon": 2, "turmeric": 2, "garam-masala": 4, "curry-powder": 6, "spice-blend": 7, "suya-spice": 9, "dried-oregano": 1.5, "mixed-herbs": 2, "ground-ginger": 2,
          "allspice": 1.5, "cloves": .2, "nutmeg": .6, "star-anise": 1, "bay-leaf": .1, "cinnamon-stick": 1, "kaffir-lime-leaves": 1, "ras-el-hanout": 6, "cardamom": 1.5, "cumin-seeds": 3, "coriander-seeds": 4, "mustard-seeds": 4, "salt": 7}


def tone_down(recipe, ing_by_id):
    cured = sum(grams_for(l.get("qty"), l.get("unit"), ing_by_id[l["id"]]) or 0 for l in recipe["ingredients"] if l["id"] == "salt") / recipe["servings"] > 12      # gravlax, a salt crust
    for l in recipe["ingredients"]:
        most, g = STRONG.get(l["id"]), grams_for(l.get("qty"), l.get("unit"), ing_by_id[l["id"]])
        if l["id"] == "dried-chillies" and not re.search(r"ancho|guajillo|pasilla|mulato|kashmiri|mild", l.get("note", ""), re.I):
            most = 4                              # soaked chillies are weighed wet; the big Mexican ones are mild
        if most and g and g > 1.2 * most * recipe["servings"] and not (cured and l["id"] == "salt"):
            l["qty"], l["unit"] = tidy_grams(most * recipe["servings"], ing_by_id[l["id"]])


def convert(src, matcher, ing_by_id, added_each):
    src["servings"] = FIXES["servings"].get(f"{'ut' if src['source'] == 'unitools' else 'fr'}-{slugify(src['srcId'])}", src["servings"])
    got, reason = build_lines(src, matcher, ing_by_id, added_each)
    if reason:
        return None, reason
    lines, estimated = got
    if not src["steps"]:
        return None, "no method steps"
    by_hand = FIXES["amounts"].get(f"{'ut' if src['source'] == 'unitools' else 'fr'}-{slugify(src['srcId'])}", {})
    for l in lines:
        if l["id"] in by_hand:
            l["qty"], l["unit"] = by_hand[l["id"]]
    dried_beans(lines, src["steps"])
    prefix = "ut" if src["source"] == "unitools" else "fr"
    ids = [l["id"] for l in lines]
    tools = infer_tools(src["toolText"])
    cat = src["category"]
    recipe = {
        "id": f"{prefix}-{slugify(src['srcId'])}",
        "name": src["name"].strip(),
        "description": src["description"],
        "cuisine": cuisine_for(src["cuisineRaw"]),
        "origin": src["origin"],
        "mealTypes": src["mealTypes"],
        "servings": int(src["servings"] or 4),
        "prepMins": int(src["prepMins"]), "cookMins": int(src["cookMins"]),
        "difficulty": src["difficulty"],
        "spice": src["spice"] or 0,
        "cost": guess_cost(ids, ing_by_id),
        "tools": tools,
        "onePot": False,
        "batchCook": cat in ("soup",) or "slow-cooker" in tools,
        "freezerFriendly": cat in ("soup",),
        "goodForLeftovers": cat in ("soup",),
        "lunchbox": cat in ("salad",),
        "season": "all year",
        "tags": [t for t in dict.fromkeys(src["tags"]) if t and t.lower() != src["origin"].lower()][:5],
        "ingredients": lines,
        "steps": src["steps"],
        "source": {k: src["source_info"][k] for k in ("name", "url", "licence", "author")},
    }
    if src.get("nativeName") and src["nativeName"] != recipe["name"]:
        recipe["nativeName"] = src["nativeName"]
    if estimated:
        recipe["quantitiesEstimated"] = True
    if src.get("photo"):
        recipe["photo"] = src["photo"]
    elif recipe["id"] in PHOTOS:
        recipe["photo"] = PHOTOS[recipe["id"]]
    if recipe_kcal_per_portion(recipe, ing_by_id) is None:
        return None, "an ingredient amount has no weight"
    if not fit_servings(recipe, ing_by_id):
        k = recipe_kcal_per_portion(recipe, ing_by_id)
        return None, f"implausible calories ({k:.0f} kcal per portion even after adjusting servings)"
    if estimated:
        tone_down(recipe, ing_by_id)
    mild_chilli(recipe)
    hot = spice_level(recipe["ingredients"], recipe["servings"], ing_by_id)
    recipe["spice"] = max(recipe["spice"], hot) if src["source"] == "unitools" else max(recipe["spice"], 1) if hot > 1 else recipe["spice"]
    meat_note(recipe)
    return recipe, None


COOK_THROUGH = re.compile(r"(chicken|turkey|duck|goose|guinea-fowl|quail|pork|gammon|sausage|mince)(?!.*(stock|broth|fat|cube))")


def meat_note(r):
    """UK advice is that pork, poultry and mince reach 70°C all through. Some recipes stop sooner; say so."""
    if not any(COOK_THROUGH.search(l["id"]) for l in r["ingredients"]) or any("UK food safety advice" in s for s in r["steps"]):
        return
    temps, rare = [], False
    for s in r["steps"]:
        if re.search(r"(?i)\binternal\w*|thermometer|\bcore temp|thickest part|inside (?:registers|reads|reaches)|(?:middle|centre|center) (?:registers|reads|reaches)", s):
            found = [int(a) if u == "C" else round((int(a) - 32) * 5 / 9) for a, u in re.findall(r"(\d{2,3}) ?°([CF])", s)]
            temps += [t for t in found if 40 <= t < 100]
            rare = rare or "rare" in s.lower()
    if temps and (max(temps) < 70 or (rare and min(temps) < 70)):
        r["steps"].append(f"Safety note: the temperature given here is {min(temps)}°C. UK food safety advice is to cook pork, poultry and minced meat "
                          "until the middle has been at 70°C for 2 minutes, with no pink meat left.")


def load_time_fixes():
    """{dish name (lower case) or recipe id: (preparing, cooking, waiting)}, from time_fixes.txt."""
    fixes = {}
    for line in (TOOLS / "time_fixes.txt").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            name, *minutes = [x.strip() for x in line.split("|")]
            fixes[name.lower()] = tuple(int(m) for m in minutes)
    return fixes


def set_times(r, source, fixes):
    """Tell waiting (chilling, soaking, marinating, rising) from cooking. ForkRecipe counts it as cooking,
    UniTools counts short waits as preparing and leaves out the long ones; the method says which is which."""
    by_hand = fixes.get(r["id"]) or fixes.get(r["name"].lower())
    if by_hand:
        prep, cook, wait = by_hand
    elif source not in OLD_SOURCES:
        return
    else:
        prep, cook = r["prepMins"], r["cookMins"]
        usual_prep, cooking, wait = estimate_times(r["steps"], len(r["ingredients"]))
        if wait < 30:
            wait = 0
        if source == "unitools":
            prep, cook, wait = tell_waiting_apart(prep, cook, 0, (usual_prep, cooking, wait))
        else:
            left = cook - wait
            if wait and cook >= cooking + 30:
                cook = left if .7 * cooking <= left <= 1.4 * cooking + 5 else cooking
            elif cook >= cooking + 480:             # the method gives the wait in words we can't read
                cook, wait = cooking, cook - cooking
    r["prepMins"], r["cookMins"] = tidy_minutes(prep), tidy_minutes(cook)
    r.pop("waitMins", None)
    if wait:
        r["waitMins"] = tidy_minutes(wait)


def write_lines(path, items):
    """A JSON array with one compact item per line."""
    path.write_text("[\n" + ",\n".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in items)
                    + "\n]\n", encoding="utf-8")


# ---- the ordinary-text sources

SAME_WORD = {"lasagna": "lasagne", "omelet": "omelette", "kabob": "kebab", "kabab": "kebab", "mac": "macaroni", "humus": "hummus", "houmous": "hummus",
             "gulash": "goulash", "garbanzo": "chickpea", "eggplant": "aubergine", "zucchini": "courgette", "shrimp": "prawn",
             "cilantro": "coriander", "burger": "hamburger", "gluten": "", "free": "", "vegan": "", "basic": "", "best": "", "quick": "", "my": "", "s": "", "n": "", "of": "", "in": ""}


def dish_key(name):
    """name_key() that also sees through spellings: "Lasagna" and "Traditional Lasagne"."""
    words = [SAME_WORD.get(canon(w), canon(w)) for w in name_key(name).split()]
    return " ".join(sorted({w for w in words if w})) or slugify(name)


# Reading, converting and word-checking are shared between processes (at most half of the computer's).
WORKERS = max(1, min(6, (os.cpu_count() or 2) // 2))
_worker = {}


def start_worker(ingredients, wording):
    ing_by_id = {i["id"]: i for i in ingredients}
    _worker.update(ing_by_id=ing_by_id, matcher=StrictMatcher(wording, ing_by_id))


def load_line_fixes():
    """{recipe id: [(words in the source's line, the line to use instead or "-")]} from tools/line_fixes.txt."""
    fixes = {}
    for line in (TOOLS / "line_fixes.txt").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            rid, words, new = (x.strip() for x in line.split("|")[:3])
            fixes.setdefault(rid, []).append((words.lower(), new))
    return fixes


def fix_lines(src, fixes):
    """Correct slips in the source's own ingredient list ("5 tsp" for "½ tsp") before it's read."""
    rid = f"{PREFIX[src['source']]}-{slugify(src['srcId'])}"
    for words, new in fixes.get(rid, ()):
        hits = [n for n, l in enumerate(src["lines"]) if words.lstrip("? ") in l["text"].lower()]
        if not hits and words.startswith("?"):    # two of the source's pages have the same name, and this is the other one
            continue
        if len(hits) != 1:
            raise ValueError(f"line_fixes.txt: '{words}' is in {len(hits)} lines of {rid}, not 1")
        n = hits[0]
        part = "" if new.startswith("!") else src["lines"][n].get("part")      # "!": needed, though its heading is only "Serving"
        src["lines"][n:n + 1] = [] if new == "-" else [{**parse_line(new.lstrip("! ")), "part": part}]


def read_part(raw, part):
    """One share of the ordinary-text sources, converted:
    [(source, id there, recipe or None, why not)], [(source, title, why it was skipped)]."""
    if part is None:
        plain, plain_skipped, medline, medline_skipped = import_plain.load_plain(
            raw / "public-domain-recipes" / "repo", raw / "based.cooking" / "repo", raw / "medlineplus")
        written = import_plain.load_written(TOOLS / "howtocook_en.md", "howtocook", "Chinese")
        written += import_plain.load_written(TOOLS / "our_recipes.md", "own")
        found, skipped = plain + medline + written, [("pdr", *s) for s in plain_skipped] + [("medlineplus", *s) for s in medline_skipped]
    else:
        found, skipped = import_wikibooks.load(raw / "wikibooks" / "pages.json", part)
        skipped = [("wikibooks", *s) for s in skipped]
    by_hand = {}
    for line in (TOOLS / "skip_recipes.txt").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            name, _, why = line.partition("|")
            by_hand[name.strip().lower()] = why.strip()
    rows, times, line_fixes = [], load_time_fixes(), load_line_fixes()
    for src in found:
        fix_lines(src, line_fixes)
        src["servings"] = FIXES["servings"].get(f"{PREFIX[src['source']]}-{slugify(src['srcId'])}", src.get("servings"))
        if src["name"].lower() in by_hand:
            skipped.append((src["source"], src["name"], by_hand[src["name"].lower()]))
            continue
        r, reason = convert_text(src, _worker["matcher"], _worker["ing_by_id"], cuisine_for)
        if r:
            set_times(r, src["source"], times)
            meat_note(r)
            if r["id"] in PHOTOS:
                r["photo"] = PHOTOS[r["id"]]
        rows.append((src["source"], src["srcId"], r, reason))
    return rows, skipped


def check_words(recipes):
    """Make each recipe's words match its safe ingredients (coeliac and nut safety), apply the hand-reviewed
    fixes in tools/recipe_fixes.json, then scan what's left: [(recipe, changed?, fix verdict, problems)]."""
    ing_by_id, rows = _worker["ing_by_id"], []
    for r in recipes:
        changed = make_text_safe(r, ing_by_id)
        verdict = apply_fixes(r, ing_by_id)
        drop_chat(r, ing_by_id)
        rows.append((r, changed, verdict, scan_recipe(r, ing_by_id)))
    return rows


def quality(r, ing_by_id):
    """Which of several recipes for the same dish to keep: gluten- and nut-free first,
    then the one that states its own times, servings and amounts."""
    f = diet_facts(r, ing_by_id)
    return (f["gf"] and f["nf"], f["gf"], f["nf"], not r.get("amountsEstimated"), not r.get("timesEstimated"), not r.get("servingsEstimated"), min(len(r["steps"]), 6), len(r["description"]) > 20)


def leave_out_duplicates(out, report):
    """Leave out the second copy of a dish that both older sources have (duplicates.txt).
    The one kept takes its photo if it has none, and its name as a search word.
    Returns [(name, id of the one kept, cuisine)] so the other sources don't bring the dish back."""
    by_id, gone, names = {r["id"]: r for rs in out.values() for r in rs}, set(), []
    for line in (TOOLS / "duplicates.txt").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        keep, others = [x.strip() for x in line.split("|")]
        for other in (x.strip() for x in others.split(",")):
            if keep not in by_id or other not in by_id or keep in gone or other in gone:
                sys.exit(f"duplicates.txt: check '{line}' (is the id right?)")
            a, b = by_id[keep], by_id[other]
            if b.get("photo") and not a.get("photo"):
                a["photo"] = b["photo"]
            if b["name"] not in a["tags"]:
                a["tags"].append(b["name"])
            gone.add(other)
            names.append((b["name"], keep, b["cuisine"]))
            report["left_out_twice"].append((other, f"same dish as {keep}"))
    for source in out:
        out[source] = [r for r in out[source] if r["id"] not in gone]
    return names


def choose_new(rows, ing_by_id, taken_names, report):
    """The recipes to add from the ordinary-text sources: {source: [recipe]}, {source: [gluten-/nut-free version]}."""
    good = []
    for n, (source, src_id, r, reason) in enumerate(rows):
        if reason:
            report[f"{source}_rejected"].append((src_id, reason))
        else:
            good.append((quality(r, ing_by_id), -n, source, src_id, r))
    good.sort(key=lambda g: g[:2], reverse=True)

    seen = collections.defaultdict(list)          # dish -> [(id, cuisine)]
    for name, rid, cuisine in taken_names:
        seen[dish_key(name)].append((rid, cuisine))
    out, versions, ids = {s: [] for s in NEW_SOURCES}, {s: [] for s in NEW_SOURCES}, {rid for _, rid, _ in taken_names}
    for _, order, source, src_id, r in good:
        key = dish_key(r["name"])
        same = [rid for rid, c in seen[key] if c == r["cuisine"] or "international" in (c, r["cuisine"]) or {c, r["cuisine"]} == {"american", "mexican"}]
        if same:                                  # the same name from another cuisine is another dish ("Rice", "Meatballs")
            report[f"{source}_duplicate"].append((src_id, f"same dish as {same[0]}"))
            continue
        while r["id"] in ids:
            r["id"] += "-2"
        ids.add(r["id"])
        seen[key].append((r["id"], r["cuisine"]))
        out[source].append((order, r))
    for s, rows in out.items():
        out[s] = [r for _, r in sorted(rows, key=lambda x: -x[0])]
        for r in out[s]:
            f = diet_facts(r, ing_by_id)
            v = None if f["gf"] and f["nf"] else make_free_version(r, ing_by_id, keep_notes=True)
            if not v:
                continue
            vf = diet_facts(v, ing_by_id)
            if not (vf["gf"] and vf["nf"]):
                r["variants"] = [x for x in r["variants"] if x["id"] != v["id"]]
                if not r["variants"]:
                    del r["variants"]
                continue
            versions[s].append(v)
    return out, versions


def safe_or_out(out, versions, found, report):
    """The last check: a gluten-free or nut-free recipe whose words still mention gluten or nuts is left out.
    `found`: recipe id -> what the scan found."""
    dropped = set()
    for s in NEW_SOURCES:
        for table in (versions, out):
            keep = []
            for r in table[s]:
                if found.get(r["id"]):
                    where, word, context = found[r["id"]][0]
                    report["unsafe_words"].append((r["id"], f"{where} says '{word}': {context}"))
                    dropped.add(r["id"])
                else:
                    keep.append(r)
            table[s] = keep
        versions[s] = [v for v in versions[s] if v["convertedFrom"] not in dropped]
        for r in out[s]:
            if r.get("variants"):
                r["variants"] = [x for x in r["variants"] if x["id"] not in dropped]
                if not r["variants"]:
                    del r["variants"]


def main(raw):
    raw = Path(raw)
    ingredients, p2i, problems = load_ingredients()
    everything, wording, more, _ = load_extra(ingredients, p2i, weights=False)
    problems += more
    if problems:
        sys.exit("Ingredient table problems:\n  " + "\n  ".join(problems))
    ing_by_id = {i["id"]: i for i in everything}
    matcher = Matcher(p2i)
    FINER["matcher"] = StrictMatcher(wording, ing_by_id)
    added_each = {}

    ours = []
    index = json.loads((DATA / "recipes" / "index.json").read_text(encoding="utf-8"))
    own_batches = [b for b in index["batches"] if b.startswith("batch-")]
    for b in own_batches:
        ours += json.loads((DATA / "recipes" / b).read_text(encoding="utf-8"))
    taken = {name_key(r["name"]): r["id"] for r in ours}

    report = collections.defaultdict(list)
    out = {"unitools": [], "forkrecipe": []}
    fork, fork_skipped = import_forkrecipe.load(raw / "forkrecipe" / "repo")
    uni, uni_skipped = import_unitools.load(raw / "unitools" / "repo" / "unitools-recipes-v1.json")
    for slug, why in fork_skipped:
        report["fork_skipped"].append((slug, why))
    nutrition_gaps = []
    diet_mismatch = []
    times = load_time_fixes()
    for src in uni + fork:   # UniTools first: real quantities win a duplicate
        r, reason = convert(src, matcher, ing_by_id, added_each)
        if reason:
            report[f"{src['source']}_rejected"].append((src["srcId"], reason))
            continue
        key = name_key(r["name"])
        if key in taken:
            report[f"{src['source']}_duplicate"].append((src["srcId"], f"same dish as {taken[key]}"))
            continue
        taken[key] = r["id"]
        set_times(r, src["source"], times)
        out[src["source"]].append(r)
        if src.get("srcNutrition"):
            ours_k = recipe_kcal_per_portion(r, ing_by_id) * r["servings"] / (src["servings"] or 1)
            theirs = src["srcNutrition"]["calories"]
            if theirs and abs(ours_k - theirs) / theirs > 0.4 and abs(ours_k - theirs) > 150:
                nutrition_gaps.append((r["id"], round(ours_k), theirs))
        if src.get("srcDiets") is not None:
            f = diet_facts(r, ing_by_id)
            for tag, ok in (("vegetarian", f["vegetarian"]), ("vegan", f["vegan"]), ("gluten-free", f["gf"])):
                if (tag in src["srcDiets"]) and not ok:
                    diet_mismatch.append((r["id"], f"source says {tag}, ours says not"))
                if tag == "vegetarian" and ok and tag not in src["srcDiets"] and "pescatarian" not in src["srcDiets"]:
                    diet_mismatch.append((r["id"], "ours says vegetarian, source doesn't"))

    twice = leave_out_duplicates(out, report)

    # Gluten-free / nut-free versions of imported recipes.
    converted = {"unitools": [], "forkrecipe": []}
    for srcname, recipes in out.items():
        for r in recipes:
            f = diet_facts(r, ing_by_id)
            if f["gf"] and f["nf"]:
                continue
            v = make_free_version(r, ing_by_id)
            if not v:
                continue
            vf = diet_facts(v, ing_by_id)
            if not (vf["gf"] and vf["nf"]):   # e.g. other unsafe extras remain
                r["variants"] = [x for x in r.get("variants", []) if x["id"] != v["id"]] or None
                if r["variants"] is None:
                    del r["variants"]
                continue
            if not fit_servings(v, ing_by_id):
                r["variants"] = [x for x in r["variants"] if x["id"] != v["id"]]
                if not r["variants"]:
                    del r["variants"]
                continue
            converted[srcname].append(v)

    # The ordinary-text sources. The older recipes are finished with, so every ingredient can have its exact weights now.
    for i in ingredients:
        add_weights(i)
    taken_names = [(r["name"], r["id"], r["cuisine"]) for r in ours + out["unitools"] + out["forkrecipe"]] + twice
    with ProcessPoolExecutor(WORKERS, initializer=start_worker, initargs=(everything, wording)) as pool:
        shares = WORKERS * 2
        plain = pool.submit(read_part, raw, None)          # the longest job, so it starts first
        parts = list(pool.map(read_part, [raw] * shares, [(k, shares) for k in range(shares)])) + [plain.result()]
        new_rows = [row for rows, _ in parts for row in rows]
        new_skipped = [s for _, skipped in parts for s in skipped]
        read = {f"{PREFIX[source]}-{slugify(src_id)}" for source, src_id, _, _ in new_rows}
        unused = [rid for rid in load_line_fixes() if rid not in read]
        if unused:
            sys.exit("line_fixes.txt has recipes that weren't read (is the id right?): " + ", ".join(unused))
        new_out, new_versions = choose_new(new_rows, ing_by_id, taken_names, report)
        out.update(new_out)
        converted.update(new_versions)

        # Make every recipe's words match its safe ingredients, and scan the result.
        everyone = [r for table in (out, converted) for rs in table.values() for r in rs]
        chunks = [everyone[i:i + 60] for i in range(0, len(everyone), 60)]
        checked = {row[0]["id"]: row for rows in pool.map(check_words, chunks) for row in rows}
    text_fixed = sum(changed for _, changed, _, _ in checked.values())
    dropped = {rid for rid, (_, _, verdict, _) in checked.items() if verdict == "drop"}
    for srcname in out:
        bad = [r["id"] for r in out[srcname] if r["id"] in dropped]
        if bad:
            sys.exit(f"recipe_fixes.json asks to drop {bad}, but only converted versions can be dropped")
        out[srcname] = [checked[r["id"]][0] for r in out[srcname]]
        converted[srcname] = [checked[v["id"]][0] for v in converted[srcname] if v["id"] not in dropped]
        for r in out[srcname]:
            if r.get("variants"):
                r["variants"] = [x for x in r["variants"] if x["id"] not in dropped]
                if not r["variants"]:
                    del r["variants"]
    safe_or_out(out, converted, {rid: row[3] for rid, row in checked.items()}, report)
    known = {r["id"] for table in (out, converted) for rs in table.values() for r in rs} | {r["id"] for r in ours}
    known |= {rid + v for rid, _ in report["left_out_twice"] for v in ("", "-gf", "-nf", "-gfnf")}      # left out on purpose
    lost = [rid for rid, fix in FIXES["fixes"].items() if rid not in known and not fix.get("drop")] + [n for n in times if re.match("(?:fr|ut|wb|pd|ml|hc|own)-", n) and n not in known]
    if lost:
        print("fixes for recipes that aren't there (is the id right?):", ", ".join(lost))

    # Write ingredients (drop the importer-only "new" marker).
    used = {l["id"] for rs in list(out.values()) + list(converted.values()) for r in rs for l in r["ingredients"]}
    used |= {l["id"] for r in ours for l in r["ingredients"]}
    final_ings, new_used = [], 0
    for i in everything:
        is_new = i.pop("new", False)
        if is_new and i["id"] not in used:
            continue
        new_used += is_new
        final_ings.append(i)
    for p in add_groups(final_ings):
        print("PROBLEM:", p)
    (DATA / "ingredients.json").write_text(
        "[\n" + ",\n".join("  " + json.dumps(i, ensure_ascii=False) for i in final_ings) + "\n]\n", encoding="utf-8")

    # Write batches: each original followed by its converted version.
    for folder in (DATA / "recipes", DATA / "steps"):
        for old in folder.glob("*.json"):
            if old.name.startswith(tuple(p + "-" for p in PREFIXES.values())):
                old.unlink()
    batches = list(own_batches)
    for srcname, prefix in PREFIXES.items():
        by_orig = collections.defaultdict(list)
        for v in converted[srcname]:
            by_orig[v["convertedFrom"]].append(v)
        # A recipe and its converted version always share a file.
        chunk, chunks = [], []
        for r in out[srcname]:
            chunk += [r] + by_orig.get(r["id"], [])
            if len(chunk) >= BATCH_SIZE:
                chunks.append(chunk)
                chunk = []
        if chunk:
            chunks.append(chunk)
        for n, ch in enumerate(chunks, 1):
            name = f"{prefix}-{n:02d}.json"
            for r in ch:
                r.pop("convertedFrom", None)
                if srcname == "own":              # like the first batch: no source means written for this app
                    r.pop("source", None)
            # Method steps go in a separate file, loaded when a recipe is opened,
            # so the recipe list starts quickly. One recipe per line keeps diffs readable.
            steps = {r["id"]: r.pop("steps") for r in ch}
            write_lines(DATA / "recipes" / name, ch)
            (DATA / "steps").mkdir(exist_ok=True)
            (DATA / "steps" / name).write_text(
                "{\n" + ",\n".join(f"{json.dumps(k)}:{json.dumps(v, ensure_ascii=False, separators=(',', ':'))}"
                                   for k, v in steps.items()) + "\n}\n", encoding="utf-8")
            batches.append(name)
    (DATA / "recipes" / "index.json").write_text(json.dumps({"batches": batches}, indent=2) + "\n", encoding="utf-8")

    # Report.
    def section(title, rows, limit=None):
        lines = [f"\n## {title} ({len(rows)})\n"]
        for a, b in rows[:limit] if limit else rows:
            lines.append(f"- `{a}`: {b}")
        if limit and len(rows) > limit:
            lines.append(f"- … and {len(rows) - limit} more")
        return lines

    reasons = collections.Counter(re.sub(r":.*", "", why) for k in ("unitools_rejected", "forkrecipe_rejected")
                                  for _, why in report[k])
    short = lambda why: re.sub(r"\d+", "N", re.sub(r"\s*[:(].*", "", why))
    new_reasons = collections.Counter(short(why) for s in NEW_SOURCES for _, why in report[f"{s}_rejected"])
    md = ["# Recipe import report", "",
          "Generated by `python tools/import_all.py raw`. Sources and licences: see DATA_LICENSE.md.", "",
          f"- UniTools: {len(uni)} read, {len(out['unitools'])} imported, {len(converted['unitools'])} "
          f"gluten-/nut-free versions added",
          f"- ForkRecipe: {len(fork) + len(fork_skipped)} read, {len(fork_skipped)} skipped as non-meals, "
          f"{len(out['forkrecipe'])} imported, {len(converted['forkrecipe'])} gluten-/nut-free versions added",
          *(f"- {label}: {sum(row[0] == s for row in new_rows)} read, {len(out[s])} imported, {len(converted[s])} gluten-/nut-free versions added"
            for s, label in (("wikibooks", "Wikibooks Cookbook"), ("pdr", "Public Domain Recipes and based.cooking"), ("medlineplus", "MedlinePlus"), ("howtocook", "HowToCook (translated)"), ("own", "Written for this app"))),
          f"- Ingredients in the master list: {len(final_ings)} ({new_used} added for the imports)",
          "", "Top rejection reasons (ForkRecipe, UniTools): " + ", ".join(f"{r} ({n})" for r, n in reasons.most_common(8)),
          "", "Why recipes from the ordinary-text sources were left out (anything uncertain is): " + ", ".join(f"{r} ({n})" for r, n in new_reasons.most_common(12))]
    md += section("Left out by the last safety scan (gluten or nut words the rewrites couldn't make safe)", report["unsafe_words"])
    for s, label in (("wikibooks", "Wikibooks"), ("pdr", "public-domain sites"), ("medlineplus", "MedlinePlus"), ("howtocook", "HowToCook (translated)"), ("own", "Written for this app")):
        md += section(f"Left out: {label}", sorted(report[f"{s}_rejected"], key=lambda x: short(x[1])), 400)
        md += section(f"Duplicates skipped: {label}", report[f"{s}_duplicate"], 200)
    md += section("Pages skipped (not a dish, or no ingredients or method)", [(t, why) for _, t, why in new_skipped], 200)
    md += section("Rejected: UniTools", report["unitools_rejected"])
    md += section("Rejected: ForkRecipe", report["forkrecipe_rejected"])
    md += section("The same dish in both older sources, one kept (duplicates.txt)", report["left_out_twice"])
    md += section("Duplicates skipped: UniTools", report["unitools_duplicate"])
    md += section("Duplicates skipped: ForkRecipe", report["forkrecipe_duplicate"])
    md += section("Calories differ a lot from the source's own figure (ours used)",
                  [(a, f"ours ≈{b} kcal, source {c} kcal per portion") for a, b, c in nutrition_gaps])
    md += section("Diet tag disagreements with the source (check the mapping)", diet_mismatch)
    md += section("Converted versions dropped by hand review (recipe_fixes.json)", [(d, "dropped") for d in sorted(dropped)])
    md += section("Ingredients given a guessed weight per piece", [(k, f"{v} g each") for k, v in added_each.items()])
    md += section("ForkRecipe recipes skipped as components (sauces, stocks, drinks, breads)", report["fork_skipped"], 40)
    (ROOT / "tools" / "import_report.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    total = len(ours) + sum(len(v) for v in out.values()) + sum(len(v) for v in converted.values())
    print("imported: " + ", ".join(f"{p} {len(out[s])} (+{len(converted[s])} versions)" for s, p in PREFIXES.items()) + f"; total recipes {total}")
    print(f"left out by the last safety scan: {len(report['unsafe_words'])}")
    print("rejections:", dict(reasons.most_common(10)))
    print(f"nutrition gaps: {len(nutrition_gaps)}, diet mismatches: {len(diet_mismatch)}, guessed piece weights: {len(added_each)}")
    print(f"safety text rewrites: {text_fixed} recipes; versions dropped by review: {len(dropped)}")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    main(sys.argv[1])
