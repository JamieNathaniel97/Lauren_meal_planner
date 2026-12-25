"""Shared code for the recipe importers (ForkRecipe, UniTools).

Source data is treated purely as data: nothing from it is executed, and its
text is only copied into recipe fields. See tools/import_all.py.
"""

import json
import math
import re
import unicodedata
from pathlib import Path

from ingnorm import norm

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"

AISLES = {"fv": "fruit-veg", "mf": "meat-fish", "de": "dairy-eggs", "td": "tins-dry",
          "ss": "spices-sauces", "bk": "bakery", "fz": "frozen", "dr": "drinks"}
STORAGE = {"c": "cupboard", "f": "fridge", "s": "spices", "v": "fruit-veg", "z": "freezer"}
LABELS = {
    "GF": "Often contains wheat or is contaminated; choose one labelled gluten-free.",
    "SP": "Spice blends can contain wheat flour or be packed with nuts; check the label.",
    "ST": "Many stock cubes contain wheat; check it is labelled gluten-free.",
    "MT": "Processed meat can contain wheat (rusk); check the label.",
    "BR": "Recipes vary by brand (wheat, nuts); check the label.",
    "NUT": "Can be made alongside nuts; check 'may contain' warnings if nuts are a problem.",
    "OAT": "Oats are often contaminated with wheat; use oats labelled gluten-free. Some coeliacs also react to oats.",
}
VALID_FLAGS = {"meat", "pork", "fish", "shellfish", "dairy", "egg", "honey", "gluten", "coconut",
               "pine-nut", "alcohol", "animal-rennet", "gelatin"}
VALID_ALLERGENS = {"gluten", "peanuts", "nuts", "milk", "eggs", "fish", "crustaceans", "molluscs",
                   "sesame", "soya", "celery", "mustard", "lupin", "sulphites"}

# Grams per unit when an ingredient has no figure of its own. Must match
# DEFAULT_UNIT_GRAMS in js/derive.js.
DEFAULT_UNIT_GRAMS = {"tsp": 5, "tbsp": 15, "pinch": 0.5, "ml": 1, "g": 1, "kg": 1000, "l": 1000,
                      "sprig": 1, "leaf": 0.3, "slice": 25, "bunch": 25, "handful": 30, "clove": 4,
                      "cm": 5, "stick": 40, "tin": 400}
# Rough grams for "1 of these" by aisle, used when a new ingredient is counted
# in pieces but has no "each" weight yet.
EACH_BY_AISLE = {"fruit-veg": 120, "meat-fish": 150, "dairy-eggs": 50, "bakery": 60, "spices-sauces": 1}


# ------------------------------------------------------------------ ingredients

def _phrases(text):
    return [p.strip() for p in text.split(",") if p.strip()]


def ingredient_from_row(cols, where, problems):
    """One 10-column table row (see ingredient_master_new.txt) -> an ingredient."""
    iid, name, _, flags, allergens, aisle, storage, nut, units, label = cols
    flags = [f for f in flags.replace(" ", "").split(",") if f]
    allergens = [a for a in allergens.replace(" ", "").split(",") if a]
    bad = [f for f in flags if f not in VALID_FLAGS] + [a for a in allergens if a not in VALID_ALLERGENS]
    if bad:
        problems.append(f"{where}: bad flags/allergens {bad}")
    if ("gluten" in flags) != ("gluten" in allergens):
        problems.append(f"{where}: gluten flag and allergen disagree")
    kcal, p, c, f, fib = [float(x) for x in nut.split()]
    ing = {"id": iid, "name": name, "flags": flags, "allergens": allergens,
           "aisle": AISLES[aisle], "storage": STORAGE[storage],
           "per100g": {"kcal": kcal, "protein": p, "carbs": c, "fat": f, "fibre": fib}}
    if units:
        ing["units"] = {u.split("=")[0]: float(u.split("=")[1]) for u in units.split(",")}
    if label:
        ing["checkLabel"] = LABELS[label]
    ing["new"] = True
    return ing


def load_weights():
    """tools/weights.txt -> {id: (units added to the app's list, units used only while importing)}.
    A value of None means "take this unit away" / "can't be guessed"."""
    out = {}
    path = TOOLS / "weights.txt"
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        iid, *cols = [c.strip() for c in line.split("|")]
        if len(cols) != 2 or iid in out:
            raise SystemExit(f"weights.txt line {n}: {'listed twice' if iid in out else 'needs 3 columns'}: {iid}")
        pairs = [dict(p.split("=") for p in c.split()) for c in cols]
        out[iid] = tuple({k: None if v in ("-", "no") else float(v) for k, v in d.items()} for d in pairs)
    return out


WEIGHTS = load_weights()


PIECES = {"each", "sprig", "leaf", "tin"}


def add_weights(ing, only=None):
    """Put the app-side units from weights.txt on an ingredient."""
    extra = {k: v for k, v in WEIGHTS.get(ing["id"], ({}, {}))[0].items() if only is None or k in only}
    if extra:
        units = {**(ing.get("units") or {}), **extra}
        ing["units"] = {k: int(v) if v == int(v) else v for k, v in units.items() if v is not None}
    return ing


def table_ids(path):
    """The ids of the ingredients defined in one of the ingredient tables."""
    return {l.split("|")[0].strip() for l in path.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.startswith(("#", "+"))}


def add_groups(ingredients):
    """Similar foods and "part of" links from ingredient_groups.txt, for the app's stock matching."""
    by_id = {i["id"]: i for i in ingredients}
    for i in ingredients:
        i.pop("madeFrom", None)
    problems, seen = [], set()
    for n, line in enumerate((TOOLS / "ingredient_groups.txt").read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        if "=" in line:
            iid, spoons = [x.strip() for x in line.split("=", 1)]
            if iid in by_id:
                by_id[iid].setdefault("units", {}).update({u: float(g) for u, g in (x.split() for x in _phrases(spoons))})
            continue
        whole = "<" in line
        name, ids = [x.strip() for x in line.split("<" if whole else ":", 1)]
        if whole and name not in by_id:
            problems.append(f"ingredient_groups.txt line {n}: unknown id {name}")
            continue
        for iid in _phrases(ids):
            if iid not in by_id or iid in seen:
                problems.append(f"ingredient_groups.txt line {n}: {iid} is {'listed twice' if iid in seen else 'unknown'}")
                continue
            seen.add(iid)
            by_id[iid]["madeFrom" if whole else "group"] = name
    return problems


def load_ingredients():
    """Existing ingredients.json plus the new master list. Returns
    (ingredients list, phrase->id dict, problems)."""
    problems = []
    # ingredients.json already holds the table entries after a previous run;
    # they're rebuilt from the tables, so only the hand-made ones are kept.
    master_ids = table_ids(TOOLS / "ingredient_master_new.txt") | table_ids(TOOLS / "ingredient_extra.txt")
    existing = [i for i in json.loads((ROOT / "data" / "ingredients.json").read_text(encoding="utf-8"))
                if i["id"] not in master_ids]
    by_id = {i["id"]: i for i in existing}
    for i in existing:      # the spoon weights an earlier run added are put back by load_extra()
        for u in set(i.get("units") or {}) & set(WEIGHTS.get(i["id"], ({}, {}))[0]) - PIECES:
            del i["units"][u]
        if not i.get("units"):
            i.pop("units", None)
    order = [i["id"] for i in existing]
    phrase_to_id = {}

    def add_phrase(p, iid, where):
        key = norm(p)
        if key in phrase_to_id and phrase_to_id[key] != iid:
            problems.append(f"{where}: phrase '{p}' used for both {phrase_to_id[key]} and {iid}")
            return
        phrase_to_id[key] = iid

    for line in (TOOLS / "ingredient_map_existing.txt").read_text(encoding="utf-8").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        iid, phrases = [x.strip() for x in line.split("|", 1)]
        if iid not in by_id:
            problems.append(f"map_existing: unknown id {iid}")
            continue
        for p in _phrases(phrases):
            add_phrase(p, iid, "map_existing")

    for n, line in enumerate((TOOLS / "ingredient_master_new.txt").read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        cols = [c.strip() for c in line.split("|")]
        if len(cols) != 10:
            problems.append(f"master_new line {n}: {len(cols)} columns")
            continue
        iid, phrases = cols[0], cols[2]
        if iid in by_id:
            problems.append(f"master_new line {n}: duplicate id {iid}")
            continue
        ing = ingredient_from_row(cols, f"master_new line {n}", problems)
        by_id[iid] = ing
        order.append(iid)
        for ph in _phrases(phrases):
            add_phrase(ph, iid, f"master_new line {n}")
    for i in by_id.values():   # an ingredient's own name always matches it
        phrase_to_id.setdefault(norm(i["name"]), i["id"])
    # Only the piece weights for now. ForkRecipe's amounts are proportions, and turning them into
    # spoons with the exact spice weights would double the spices the catalogue was reviewed with.
    # load_extra() adds the rest once those recipes are converted.
    return [add_weights(by_id[i], PIECES) for i in order], phrase_to_id, problems


TAKEN_AWAY = re.compile(r"\b(?:removed|discarded|from an?)\b", re.I)      # "pin bones removed", "egg yolk, from a large egg"


class Matcher:
    """Maps a free-text ingredient name to ingredient ids (longest phrase wins)."""

    def __init__(self, phrase_to_id):
        self.p2i = phrase_to_id
        self.maxlen = max(len(p.split()) for p in phrase_to_id)

    def _lookup(self, ngram):
        if ngram in self.p2i:
            return ngram
        words = ngram.split()
        for cut in ("es", "s"):
            if words[-1].endswith(cut) and len(words[-1]) > len(cut) + 2:
                cand = " ".join(words[:-1] + [words[-1][: -len(cut)]])
                if cand in self.p2i:
                    return cand
        return None

    def best(self, key):
        """(id, matched phrase) for the longest phrase inside key, or (None, None)."""
        words = key.split()
        best = None
        for n in range(min(self.maxlen, len(words)), 0, -1):
            for i in range(len(words) - n + 1):
                hit = self._lookup(" ".join(words[i:i + n]))
                if hit and (best is None or len(hit) > len(best)):
                    best = hit
            if best:
                break
        return (self.p2i[best], best) if best else (None, None)

    def match_key(self, key):
        """Ids for one normalised name. 'x or y' takes the first alternative and
        'x and y' is split into both, unless a known phrase covers the words."""
        if not key:
            return []
        iid, phrase = self.best(key)
        covers_or = " or " not in key or (phrase and " or " in phrase)
        covers_and = " and " not in key or (phrase and " and " in phrase)
        if iid and covers_or and covers_and:
            return [iid]
        if not covers_or:
            first, rest = [x.strip() for x in key.split(" or ", 1)]
            rest_words = rest.split()
            # "chicken or vegetable stock" means chicken stock, not chicken:
            # give the first alternative the second one's trailing words.
            for n in range(len(rest_words) - 1, 0, -1):
                cand = first + " " + " ".join(rest_words[-n:])
                cid, cphrase = self.best(cand)
                fid, fphrase = self.best(first)
                if cid and (not fid or (len(cphrase) > len(fphrase) and set(first.split()) & set(cphrase.split()))):
                    return self.match_key(cand)
            return self.match_key(first)
        if not covers_and:
            out = []
            for part in key.split(" and "):
                ids = self.match_key(part.strip())
                if not ids:
                    return []
                out += [i for i in ids if i not in out]
            return out
        return [iid] if iid else []

    def match(self, raw):
        """Ids for a raw source name such as 'Garlic cloves, crushed' or
        'Grated daikon, grated ginger, katsuobushi'. Returns [] if any
        listed item can't be matched."""
        text = re.sub(r"\([^)]*\)", " ", raw)
        parts = [p for p in re.split(r"[,;+]| & ", text) if p.strip()]
        choice = any(re.match(r"\s*or\b", p) for p in parts[1:])        # "goose fat, duck fat, or oil": one of them will do
        ids = []
        for part in parts:
            key = norm(part)
            if not key or ids and (choice or TAKEN_AWAY.search(part)):
                continue
            # Unmatched parts are usually prep notes ("crushed whole", "bone-in").
            ids += [g for g in self.match_key(key) if g not in ids]
        return ids


# ------------------------------------------------------------------ safety checks

_NUT_WORDS = re.compile(r"\b(almonds?|walnuts?|hazelnuts?|pecans?|cashews?|pistachios?|macadamias?|"
                        r"brazil nuts?|chestnuts?|praline|marzipan|frangipane|nut butter|nuts?|"
                        r"candlenuts?|nutella|gianduja)\b")
_PEANUT_WORDS = re.compile(r"\b(peanuts?|groundnuts?|satay|monkey nuts?)\b")
_PINE_WORDS = re.compile(r"\b(pine ?nuts?|pignoli|pesto)\b")
_GLUTEN_WORDS = re.compile(r"\b(wheat|flour|barley|rye|malt|spelt|semolina|couscous|bulgur|bulgar|"
                           r"breadcrumbs?|panko|soy sauce|shoyu|beer|ale|lager|stout|seitan|noodles?|"
                           r"pasta|bread|pastry|biscuits?|crackers?|croutons?|farro|freekeh|"
                           r"udon|ramen|orzo|gnocchi|filo|phyllo|tortillas?|pitta?|naan|roti|bun|brioche)\b")
_GLUTEN_SAFE = re.compile(r"gluten.free|rice (flour|noodles?|paper|vermicelli)|corn ?flour|cornflour|"
                          r"chickpea flour|gram flour|buckwheat|potato (flour|starch)|tapioca|coconut flour|"
                          r"cassava flour|almond flour|glass noodles?|corn tortillas?|masa|maize|teff|soy flour|"
                          r"rice bread|banana leaf|water chestnut|hazelnut flour|almond flour|nut flour")
_FISH_WORDS = re.compile(r"\b(fish|anchov\w*|katsuobushi|bonito|dashi|shrimp paste|oysters?|prawns?|shrimps?|"
                         r"crab|lobster|clams?|mussels?|squid)\b")
_MEAT_WORDS = re.compile(r"\b(bacon|ham|lard|pork|beef|chicken|lamb|mutton|veal|duck|gelatine?|suet|"
                         r"chorizo|sausages?|prosciutto|pancetta|guanciale|salami)\b")
_NOT_MEAT = re.compile(r"vegetarian|vegan|plant.based|meat.free|meatless|chicken.of.the.woods|mushroom")
# Words that look like allergens but aren't.
_FALSE_FRIENDS = ("water chestnut", "coconut", "nutmeg", "butternut", "doughnut", "oyster mushroom",
                  "king oyster", "fish sauce", "fish-sauce", "oyster cracker", "steamed fish soy sauce")


def main_text(raw):
    """The part of a source name that says what to use: without 'or ...'
    alternatives and without purpose clauses like 'for the pastry'."""
    t = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode().lower()
    # (…or…) asides and "(peanut or canola)" lists are alternatives.
    t = re.sub(r"\(([^)]*)\)", lambda m: " " if re.search(r"\bor\b|^\s*e\.?g\.?|optional|\bper\b", m.group(1)) else f" {m.group(1)} ", t)
    t = re.split(r"\bor\b", t)[0]
    purpose = (r"(pastry|dough|filling|crust|crouton|glaze|sauce|batter|coating|custard|syrup|pasta|noodle|"
               r"noodles|farro|praline|caramel|cream|fish|pork|chicken|frying|dusting|poaching|sealing|serving|"
               r"garnish|patting|cooking|water|marinade|topping|icing|base|filo|phyllo|tedouira|pastry cream)")
    t = re.sub(rf"\b(for|to|in) (the |a |an )?{purpose}\b.*", " ", t)
    t = re.sub(rf"\s[-–—]+\s*{purpose}\b.*", " ", t)      # "Caster sugar — pastry"
    if "mushroom" in t:
        t = t.replace("oyster", " ")
    return t


def safety_issue(raw_text, ids, ing_by_id):
    """Return a reason if the source text mentions an allergen or meat that
    the matched ingredients don't carry (so a mapping can't quietly drop it).
    Alternatives the cook can choose ('sunflower or peanut oil') don't count,
    because the first option is the one used; the wording is kept in the note."""
    t = main_text(raw_text)
    for w in _FALSE_FRIENDS:
        t = t.replace(w, " ")
    if set(ids) <= {"water", "salt"}:
        return None   # "pasta cooking water": the pasta is its own line
    ings = [ing_by_id[i] for i in ids]
    allergens = {a for i in ings for a in i["allergens"]}
    flags = {f for i in ings for f in i["flags"]}
    labelled = any(i.get("checkLabel") for i in ings)
    if "pine-nut" in flags:
        t = _PINE_WORDS.sub(" ", t)
    if _PEANUT_WORDS.search(t) and "peanuts" not in allergens:
        return "mentions peanuts"
    if _NUT_WORDS.search(t) and not ({"nuts", "peanuts"} & allergens) and "free" not in t:
        return "mentions nuts"
    if _PINE_WORDS.search(t) and "pine-nut" not in flags:
        return "mentions pine nuts or pesto"
    if _GLUTEN_WORDS.search(t) and "gluten" not in flags and not labelled and not _GLUTEN_SAFE.search(t):
        return "mentions a gluten source"
    if _FISH_WORDS.search(t) and not ({"fish", "shellfish"} & flags):
        return "mentions fish or seafood"
    if _MEAT_WORDS.search(t) and not ({"meat", "fish", "shellfish", "gelatin"} & flags) and not _NOT_MEAT.search(t):
        return "mentions meat"
    return None


# ------------------------------------------------------------------ quantities

def grams_for(qty, unit, ing):
    """Mirror of gramsFor() in js/derive.js."""
    if qty is None:
        return 0
    unit = unit or "each"
    per = (ing.get("units") or {}).get(unit, DEFAULT_UNIT_GRAMS.get(unit))
    return None if per is None else qty * per


def nice_number(x):
    """Round a quantity for display."""
    if x is None:
        return None
    if x >= 100:
        return int(round(x / 10) * 10) if x < 500 else int(round(x / 25) * 25)
    if x >= 20:
        return int(round(x / 5) * 5)
    if x >= 3:
        return int(round(x))
    return round(x * 4) / 4 or 0.25


LIQUIDS = {"water", "milk", "double-cream", "soy-sauce", "dark-soy", "tamari", "fish-sauce", "mirin", "sake",
           "rice-vinegar", "red-wine-vinegar", "white-wine-vinegar", "cider-vinegar", "balsamic", "malt-vinegar",
           "black-vinegar", "shaoxing", "dry-sherry", "white-wine", "red-wine", "beer", "gf-beer", "spirits",
           "dashi", "fish-stock", "coconut-milk", "coconut-cream", "coconut-water", "buttermilk", "evaporated-milk",
           "olive-oil", "vegetable-oil", "sesame-oil", "coconut-oil", "peanut-oil", "mustard-oil", "lemon-juice",
           "lime-juice", "orange-juice", "tomato-passata", "almond-milk", "soya-milk", "oyster-sauce",
           "gf-oyster-sauce", "worcestershire-sauce", "rose-water", "vanilla", "kecap-manis", "gf-kecap-manis"}


ONLY_FRYING = re.compile(r"(?:^|(?<=;) *)(?:(?:oil|vegetable oil|sunflower oil) )?for (?:deep[- ]|shallow[- ]|pan[- ])?frying *(?:$|;)", re.I)


# Signs in the method that a lot of fat is there to cook in. Without them it's eaten: the oil in a carrot cake, the ghee in a baklava.
IN_FAT = re.compile(r"\b(?:deep|shallow)[- ]?fr|\bhot (?:oil|fat|lard|ghee)\b|\b(?:cm|centimet(?:re|er)s?|inch(?:es)?) (?:deep )?of (?:the )?(?:oil|fat|lard)|\bconfit|\bsubmerge|"
                    r"\b(?:oil|fat|lard|ghee|dripping) (?:to|at|is at|reaches|registers) (?:about |around )?\d{3}|\bin (?:its|their) (?:own )?(?:rendered )?fat\b", re.I)
FRIED = re.compile(r"(?<!stir[- ])\bfr(?:y|ies|ied|ying)\b(?! pan)", re.I)


def cooked_in_fat(ing_id, steps):
    text = " ".join(steps)
    return bool(IN_FAT.search(text) or ing_id.endswith("oil") and FRIED.search(text))


def frying_note(note, steps=()):
    """What a line says about its frying oil, once: "for frying; for frying (only some is absorbed)" says it twice."""
    rest = ONLY_FRYING.sub("", note or "").strip("; ")
    slow = re.search(r"\bconfit|\bsubmerge", " ".join(steps), re.I) and not re.search(r"\bfr(?:y|ying)\b(?! pan)", " ".join(steps), re.I)
    return "; ".join(x for x in (rest, f"for {'cooking in' if slow else 'frying'} (only some is absorbed)") if x)


# Counted, not weighed or spooned: 4 bay leaves, 2 cinnamon sticks.
BY_NUMBER = {"bay-leaf", "star-anise", "cinnamon-stick", "kaffir-lime-leaves", "turmeric-leaf", "kombu", "corn-husks"}


def tidy_grams(g, ing):
    """Turn a gram amount into a friendly (qty, unit): pieces for countable
    things, spoons for small amounts, ml for liquids, grams otherwise."""
    units = ing.get("units") or {}
    if ing["id"] in LIQUIDS:
        if g < 50:
            n = g / units.get("tbsp", 15)
            return (nice_number(n), "tbsp") if n >= 1 else (max(0.25, round(g / units.get("tsp", 5) * 4) / 4), "tsp")
        return nice_number(g), "ml"
    if "clove" in units and g < 150:              # 25 g garlic is 5 cloves, not half a bulb
        return max(0.5, round(g / units["clove"]) or 0.5), "clove"
    if ing["id"] in BY_NUMBER and "each" in units:
        return max(1, round(g / units["each"])), "each"
    for u in ("each", "clove"):
        if u in units and units[u] >= 5 and ing["aisle"] in ("fruit-veg", "dairy-eggs"):
            n = g / units[u]
            if 0.4 <= n <= 30:
                return max(0.5, round(n * 2) / 2), u
    if g < 25 and ing["aisle"] in ("spices-sauces", "tins-dry") or g < 8:
        tsp = units.get("tsp", 5)
        n = g / tsp
        if n >= 3:
            return nice_number(g / units.get("tbsp", 15)), "tbsp"
        return max(0.25, round(n * 4) / 4), "tsp"
    return nice_number(g), "g"


STOCK_CUBES = {"gf-veg-stock", "gf-chicken-stock", "gf-beef-stock"}


def stock_line(qty_ml):
    """Liquid stock becomes cubes: 1 cube makes 500 ml."""
    if qty_ml and qty_ml < 200:         # half a cube in so little water would be far too salty
        return 0.5, f"dissolve half a cube in 250 ml boiling water and use {max(5, int(round(qty_ml / 5) * 5))} ml of it"
    cubes = max(0.5, math.ceil((qty_ml or 500) / 250) / 2)
    return cubes, f"made up to {int(round((qty_ml or 500) / 50) * 50)} ml with boiling water"


# ------------------------------------------------------------------ nutrition (mirror of derive.js)

def recipe_kcal_per_portion(recipe, ing_by_id):
    total = 0.0
    for line in recipe["ingredients"]:
        if line.get("optional"):
            continue
        ing = ing_by_id[line["id"]]
        g = grams_for(line.get("qty"), line.get("unit"), ing)
        if g is None:
            return None
        total += ing["per100g"]["kcal"] * g * line.get("absorb", 1) / 100
    return total / (recipe["servings"] or 1)


def diet_facts(recipe, ing_by_id):
    flags, allergens = set(), set()
    for line in recipe["ingredients"]:
        if line.get("optional"):
            continue
        ing = ing_by_id[line["id"]]
        flags |= set(ing["flags"])
        allergens |= set(ing["allergens"])
    gf = "gluten" not in flags and "gluten" not in allergens
    nf = not ({"peanuts", "nuts", "lupin"} & allergens) and "pine-nut" not in flags     # lupin can set off a peanut allergy
    veg = not ({"meat", "pork", "fish", "shellfish", "animal-rennet", "gelatin"} & flags)
    return {"gf": gf, "nf": nf, "vegetarian": veg,
            "vegan": veg and not ({"dairy", "egg", "honey"} & flags)}


KCAL_RANGE = {"dinner": (250, 900), "lunch": (200, 900), "breakfast": (150, 750),
              "snack": (60, 600), "dessert": (100, 700), "side": (40, 600)}


def fit_servings(recipe, ing_by_id, lo_s=1, hi_s=14):
    """Adjust servings so kcal per portion is plausible for the meal type.
    Returns False if no serving count in range works."""
    lo, hi = KCAL_RANGE[recipe["mealTypes"][0]]
    total = recipe_kcal_per_portion({**recipe, "servings": 1}, ing_by_id)
    if total is None:
        return False
    cur = recipe["servings"]
    if lo <= total / cur <= hi:
        return True
    # Change the serving count as little as possible.
    if total / cur > hi:
        s = max(cur, math.ceil(total / hi))
    else:
        s = min(cur, max(lo_s, math.floor(total / lo)))
    s = min(hi_s, max(lo_s, s))
    if s > max(10, cur * 3):    # needing far more portions means the amounts are off
        return False
    recipe["servings"] = s
    return lo <= total / s <= hi


# ------------------------------------------------------------------ tools, spice, cost

TOOL_RULES = [
    ("air-fryer", r"air.?fryer"),
    ("slow-cooker", r"slow.?cooker|crock.?pot"),
    ("pressure-cooker", r"pressure.?cooker|instant pot"),
    ("food-processor", r"food processor"),
    ("stick-blender", r"stick blender|immersion blender|hand blender"),
    ("blender", r"\bblender\b|\bblend (it|them|the|until|everything|to)|liquidi[sz]e"),
    ("stand-mixer", r"stand mixer|electric mixer|dough hook|paddle attachment|whisk attachment"),
    ("wok", r"\bwok\b"),
    ("griddle", r"griddle|\bcomal\b|plancha|\btawa\b"),
    ("bbq", r"barbecue|\bbbq\b|charcoal|\bsmoker\b|hot coals|embers"),
    ("grill", r"\bgrill\b|\bgrill (pan|it|them|for|under)|\bbroil|under the grill|grilled"),
    ("steamer", r"\bsteamer\b|steaming basket|steam (it|them|for|over)|bamboo steamer"),
    ("microwave", r"microwave"),
    ("oven", r"\boven\b|\bbake\b|\bbaked\b|\bbaking\b|preheat"),
    ("hob", r"\bpan\b|saucepan|skillet|frying pan|\bpot\b|casserole|dutch oven|simmer|\bboil|\bfry\b|"
            r"\bfried\b|\bsaut|stir.?fry|\bhob\b|stove|burner|\bwok\b|\bsear\b|\bheat (the|a|some|oil)"),
]


def infer_tools(text):
    t = text.lower()
    tools = [tid for tid, rx in TOOL_RULES if re.search(rx, t)]
    if "blender" in tools and "stick-blender" in tools:
        tools.remove("blender")
    return tools or ["hob"]


# How hot a gram of each is, counting one ordinary fresh chilli (15 g) as 1.
HEAT = {"red-chilli": .067, "green-chilli": .067, "scotch-bonnet": .3, "dried-chillies": .2, "chilli-powder": .3, "mild-chilli-powder": .06, "chilli-flakes": .4,
        "sriracha": .05, "chilli-oil": .045, "gochujang": .025, "gf-gochujang": .025, "harissa": .04, "doubanjiang": .035, "thai-red-paste": .04,
        "thai-green-paste": .04, "chipotle-adobo": .07, "jerk-seasoning": .13, "shito": .05, "laksa-paste": .03, "suya-spice": .1, "pickled-jalapenos": .033}


def spice_level(lines, servings, ing_by_id):
    """0 none, 1 mild, 2 medium, 3 hot, from how much chilli there is in a portion."""
    heat = [(grams_for(l.get("qty"), l.get("unit"), ing_by_id[l["id"]]) or 0) * HEAT[l["id"]]
            * (.4 if l["id"] == "scotch-bonnet" and re.search(r"\bwhole\b|pierced|pricked", l.get("note", ""), re.I)
               else .6 if re.search(r"seeds? removed|\b(?:de)?seeded\b|\bmild", l.get("note", ""), re.I) else 1)
            for l in lines if l["id"] in HEAT]
    each = sum(heat) / max(servings, 1)
    return 0 if not heat else 1 if each < .5 else 2 if each < 1.3 else 3


def mild_chilli(recipe):
    """American "chili powder" is a mild blend that goes in by the tablespoon; ours is hot unless the name says otherwise."""
    if recipe["cuisine"] in ("american", "mexican", "international"):
        for l in recipe["ingredients"]:
            if l["id"] == "chilli-powder" and not re.search(r"cayenne|\bhot\b|kashmiri|\bred\b|chipotle|gochugaru|tien tsin", l.get("note", ""), re.I):
                l["id"] = "mild-chilli-powder"


PRICEY = {"beef-steak", "lamb", "duck", "veal", "lobster", "crab", "scallops", "oysters", "king-prawns",
          "salmon", "tuna-steak", "foie-gras", "cured-ham", "mussels", "clams", "squid", "octopus", "pine-nuts"}


def guess_cost(ids, ing_by_id):
    if PRICEY & set(ids):
        return 3
    if any({"meat", "fish", "shellfish"} & set(ing_by_id[i]["flags"]) for i in ids):
        return 2
    return 1


def slugify(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def name_key(s):
    """For spotting the same dish twice."""
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\([^)]*\)", " ", s)
    s = re.sub(r"\b(classic|traditional|authentic|easy|simple|homemade|the|a|with|and|style|recipe|"
               r"italian|french|mexican|indian|chinese|japanese|thai|korean|spanish|greek|filipino|"
               r"vietnamese|turkish|moroccan|lebanese|american|british|peruvian|german)\b", " ", s)
    return " ".join(sorted(re.sub(r"[^a-z ]", " ", s).split()))


# ------------------------------------------------------------------ gluten-free / nut-free versions

# offending id -> (replacement id, [(regex in step text, replacement text)], optional note for the new line)
_BARE_FLOUR = r"(?<!gluten-free )(?<!self-raising )(?<!corn )(?<!rice )\b(plain |all.purpose |wheat |white )?flour\b"
NOT_PASTA = r"(?![- ](?:cooking )?(?:water|sauce|machine|maker|roller|attachment|bowls?|pot|pan|dish)\b)"      # "pasta water", "pasta machine"
GF_SWAPS = {
    "soy-sauce": ("tamari", [(r"\b(light |regular )?soy sauce\b", "tamari"), (r"\bshoyu\b", "tamari")]),
    "dark-soy": ("tamari", [(r"\bdark soy( sauce)?\b", "tamari"), (r"\bsoy sauce\b", "tamari")]),
    "spaghetti": ("gf-spaghetti", [(r"\b(spaghetti|linguine|bucatini|tonnarelli)\b", r"gluten-free \1")]),
    "dried-pasta": ("gf-pasta", [(rf"\bpasta\b{NOT_PASTA}", "gluten-free pasta")]),
    "plain-flour": ("gf-flour", [(r"\b(plain |all.purpose |wheat )?flour\b", "gluten-free flour")]),
    "breadcrumbs": ("gf-breadcrumbs", [(r"\b(panko )?breadcrumbs\b", "gluten-free breadcrumbs"), (r"\bpanko\b", "gluten-free breadcrumbs")]),
    "bread": ("gf-bread", [(r"\bbread\b", "gluten-free bread")]),
    "baguette": ("gf-bread", [(r"\bbaguette\b", "gluten-free bread")]),
    "tortilla-wraps": ("corn-tortillas", [(r"\b(?:flour(?:ed)? |wheat |white |whole[- ]?wheat |wholemeal )?tortillas?(?: wraps?)?\b", "corn tortillas")]),
    "egg-noodles": ("rice-noodles", [(r"\b(egg |wheat |ramen |udon )?noodles\b", "rice noodles")]),
    "soba": ("rice-noodles", [(r"\bsoba( noodles)?\b", "rice noodles")]),
    "vermicelli-wheat": ("rice-noodles", [(r"\bvermicelli\b", "rice vermicelli")]),
    "couscous": ("quinoa", [(r"\bcouscous\b", "quinoa")]),
    "bulgur": ("quinoa", [(r"\b(fine |coarse )?bulgu?a?r( wheat)?\b", "quinoa"), (r"\bcracked wheat\b", "quinoa")]),
    "barley": ("brown-rice", [(r"\b(pearl )?barley\b", "brown rice")]),
    "farro": ("brown-rice", [(r"\b(farro|freekeh|wheat berries)\b", "brown rice")]),
    "oyster-sauce": ("gf-oyster-sauce", [(r"\boyster sauce\b", "gluten-free oyster sauce")]),
    "hoisin": ("gf-hoisin", [(r"\bhoisin( sauce)?\b", "gluten-free hoisin sauce")]),
    "kecap-manis": ("gf-kecap-manis", [(r"\bkecap manis\b", "gluten-free kecap manis"), (r"\bsweet soy sauce\b", "gluten-free sweet soy sauce")]),
    "gochujang": ("gf-gochujang", [(r"\bgochujang\b", "gluten-free gochujang")]),
    "doenjang": ("miso", [(r"\bdoenjang\b", "gluten-free miso")]),
    # Bought doubanjiang and bean sauce are made with wheat; miso is the same kind of fermented paste.
    "bean-sauce": ("miso", [(r"\b(?:sweet |yellow |ground |brown )*(?:soy ?)?bean (?:sauce|paste)\b(?: \([^)]*\))?|\btian ?mian ?jiang\b", "miso")]),
    "doubanjiang": ("miso", [(r"(?<!sweet )(?<!yellow )(?<!ground )(?<!brown )\b(?:pixian |sichuan |spicy |fermented |red |hot |chill?i |broad )*(?:bean (?:paste|sauce)|doubanjiang|toban ?d?jan)\b(?: \([^)]*\))?", "miso and chilli flakes")]),
    "black-vinegar": ("rice-vinegar", [(r"\b(chinkiang |chinese )?black (rice )?vinegar\b", "rice vinegar")]),
    "shaoxing": ("dry-sherry", [(r"\bshaoxing( rice)?( wine)?\b", "dry sherry"), (r"\brice wine\b", "dry sherry")]),
    "beer": ("gf-beer", [(r"\b(dark |pale )?(beer|ale|lager|stout)\b", "gluten-free beer")]),
    "malt-vinegar": ("cider-vinegar", [(r"\bmalt vinegar\b", "cider vinegar")]),
    "puff-pastry": ("gf-pastry", [(r"\bpuff pastry\b", "gluten-free puff pastry")]),
    "shortcrust-pastry": ("gf-pastry", [(r"\b(shortcrust )?pastry\b", "gluten-free pastry")]),
    "biscuits": ("gf-biscuits", [(r"\b(digestive |graham )?(biscuits?|crackers?|cookies)\b", "gluten-free biscuits")]),
    "lasagne-sheets": ("gf-lasagne", [(r"\blasagne sheets?\b", "gluten-free lasagne sheets")]),
    "gnocchi": ("gf-gnocchi", [(r"\bgnocchi\b", "gluten-free gnocchi")]),
    "asafoetida": ("gf-asafoetida", [(r"\basafoetida\b", "gluten-free asafoetida")]),
    "porridge-oats": ("gf-oats", [(r"\b(rolled |porridge )?oats\b", "gluten-free oats")]),
    "worcestershire-sauce": ("tamari", [(r"\bworcestershire( sauce)?\b", "tamari")]),
    "fish-cake": (None, []),
    # used by the ordinary-text sources
    "self-raising-flour": ("gf-self-raising", [(r"\bself[- ]rai?s?ing flour\b", "gluten-free self-raising flour"), (_BARE_FLOUR, "gluten-free flour")]),
    "wholemeal-flour": ("gf-flour", [(r"\b(whole[- ]?(wheat|meal|grain)|graham|spelt|atta) (pastry )?flour\b", "gluten-free flour"), (_BARE_FLOUR, "gluten-free flour")]),
    "brioche": ("gf-bread", [(r"(?<!gluten-free )\b(brioche |burger |hamburger |hot dog |sandwich |soft |kaiser |potato )?(buns?|rolls?)\b", r"gluten-free \2"), (r"(?<!gluten-free )\bbrioche\b(?! ?buns?)", "gluten-free bread")]),
    "flatbread": ("gf-flatbread", [(r"(?<!gluten-free )\b(pitt?a breads?|pitt?as?|naans?( breads?)?|flat ?breads?|lavash|rotis?|chapatis?)\b", "gluten-free flatbread")]),
    # cured and ready to eat, like the sausage it stands in for: a raw one wouldn't cook through in a quick stir-fry
    "chinese-sausage": ("salami", [(r"\b(chinese sausages?|lap (cheong|xuong|chong))\b", "salami"), (r"\bsausages?\b", "salami")], "ready to eat, instead of Chinese sausage"),
    "crispy-onions": ("onion", [(r"\b(crisp(y|ed)? )?(french[- ])?fried (onions?|shallots?)\b|\bcrispy (onions?|shallots?)\b", "crisp-fried onions")],
                      "thinly sliced and fried until crisp (bought crispy onions usually contain wheat)"),
    "crackers": ("gf-crackers", [(r"(?<!gluten-free )\b(cream |ritz |soda |saltine |butter )?crackers?\b|(?<!gluten-free )\bsaltines?\b", "gluten-free crackers")]),
    "pretzels": ("gf-pretzels", [(r"(?<!gluten-free )\bpretzels?\b", "gluten-free pretzels")]),
    "stuffing": ("gf-stuffing", [(r"(?<!gluten-free )\bstuffing( mix)?\b", "gluten-free stuffing")]),
    "baking-mix": ("gf-baking-mix", [(r"\b(bisquick|(biscuit|baking|pancake|cake|cornbread|muffin) mix)\b", "gluten-free baking mix")]),
    "sponge-cake": ("gf-sponge", [(r"\b(sponge|pound|angel food) cake\b", "gluten-free sponge cake")]),
    "sponge-fingers": ("gf-sponge-fingers", [(r"\b(ladyfingers?|lady fingers?|savoiardi|sponge fingers?|boudoirs?)( biscuits)?\b", "gluten-free sponge fingers")]),
    "cornbread": ("gf-bread", [(r"\bcorn ?bread\b", "gluten-free bread")]),
    "white-sauce": ("gf-white-sauce", [(r"\b(white|b[eé]chamel|alfredo|cheese) sauce\b", r"gluten-free \1 sauce")]),
    "cream-soup": ("gf-soup", [(r"\bcream of (\w+(?: \w+)?) soup\b", r"gluten-free cream of \1 soup")]),
    "teriyaki-sauce": ("gf-teriyaki", [(r"(?<!gluten-free )\bteriyaki sauce\b", "gluten-free teriyaki sauce")]),
    "brown-sauce": ("ketchup", [(r"\b(steak|brown|hp|a\.?1\.?) sauce\b", "ketchup")]),
    "enchilada-sauce": ("salsa", [(r"\benchilada sauce\b", "tomato salsa")]),
    "suet": ("butter", [(r"\bsuet\b", "butter")], "frozen, then coarsely grated (shredded suet from a packet is coated in wheat flour)"),
    "oat-milk": ("soya-milk", [(r"\boat milk\b", "soya milk")]),
    "malted-cereal": ("gf-cereal", [(r"(?<!gluten-free )\b(corn ?flakes|rice krispies|(?:crisped|puffed|crispy) rice(?: cereal)?|cereal)\b", r"gluten-free \1")]),
}
NF_SWAPS = {
    "walnuts": ("pumpkin-seeds", [(r"\bwalnuts?\b", "pumpkin seeds")]),
    "pecans": ("pumpkin-seeds", [(r"\b(pecans?|macadamias?|brazil nuts?)\b", "pumpkin seeds")]),
    "almonds": ("sunflower-seeds", [(r"\b(flaked |slivered |blanched )?almonds?\b", "sunflower seeds")]),
    "hazelnuts": ("sunflower-seeds", [(r"\bhazelnuts?\b", "sunflower seeds")]),
    "pistachios": ("pumpkin-seeds", [(r"\bpistachios?\b", "pumpkin seeds")]),
    "cashews": ("sunflower-seeds", [(r"\bcashews?\b", "sunflower seeds")]),
    "peanuts": ("sunflower-seeds", [(r"\b(roasted |fried )?peanuts?\b", "toasted sunflower seeds")]),
    "peanut-butter": ("sunflower-butter", [(r"\bpeanut (butter|paste)\b", "sunflower seed butter")]),
    "pine-nuts": ("sunflower-seeds", [(r"\bpine ?nuts?\b", "sunflower seeds")]),
    "candlenuts": ("sunflower-seeds", [(r"\bcandlenuts?\b", "sunflower seeds"), (r"\bmacadamias?\b", "sunflower seeds")]),
    "almond-milk": ("soya-milk", [(r"\balmond milk\b", "soya milk")]),
    "mahlab": (None, []),   # dropped
    "peanut-oil": ("vegetable-oil", [(r"\b(groundnut|peanut) oil\b", "vegetable oil")]),
    # used by the ordinary-text sources
    "mixed-nuts": ("pumpkin-seeds", [(r"\b((chopped|mixed|toasted|ground|crushed) )*nuts\b", "pumpkin seeds")]),
    "nut-oil": ("olive-oil", [(r"\b(walnut|hazelnut|almond) oil\b", "olive oil")]),
    "almond-extract": ("vanilla", [(r"\balmond (extract|essence|flavou?ring)\b", "vanilla extract")]),
    "suya-spice": ("spice-blend", [(r"\b(suya (spice|pepper|mix)( mix)?|yaji)\b", "spice mix")],
                   "home-made: ground ginger, paprika, cayenne, garlic and onion powder (bought suya spice contains peanuts)"),
}
NO_CONVERT = {"strong-flour", "semolina", "rye-bread", "filo-pastry", "dumpling-wrappers",
              "curry-roux", "tonkatsu-sauce", "ponzu", "fermented-black-beans", "fermented-tofu", "ground-almonds", "chestnuts",
              "pistachios-major", "cornflakes", "sourdough-starter", "bors", "uk-black-pudding", "meatballs", "crab-sticks", "rye-flour",
              "wheat-gluten", "wheat-germ", "yeast-extract", "malt-extract", "granola", "sev", "amaretti", "pizza-dough", "filled-pasta",
              "bambara-flour", "flavoured-tofu", "marzipan", "choc-nut-spread", "pesto", "romesco", "ogbono", "soup-mix", "mole-paste",
              "laksa-paste", "marinade", "shichimi", "unsafe-sweets", "nut-liqueur", "lupini-beans", "mortadella", "kama-flour"}
FLOURS = {"plain-flour", "strong-flour", "wholemeal-flour", "self-raising-flour", "rye-flour"}
# What a swap needs besides the one ingredient: (ingredient, teaspoons for each tablespoon swapped, note).
WITH_IT = {"doubanjiang": ("chilli-flakes", .5, "with the miso, instead of chilli bean paste"), "bean-sauce": ("sugar", 1, "with the miso, instead of sweet bean sauce")}
NUT_GARNISH_MAX_SHARE = 0.25   # nuts above this share of the dish are the dish; don't swap


def offending(line, ing):
    gl = "gluten" in ing["flags"] or "gluten" in ing["allergens"]
    nt = bool({"nuts", "peanuts", "lupin"} & set(ing["allergens"])) or "pine-nut" in ing["flags"]
    return gl, nt


# "Flour" as a verb: "grease and flour the tin", "flour your hands and the board".
FLOUR_VERB = r"\b(lightly |generously |well |then )?flour ((?:the|your|an?|each|both|two|it|them)\b(?! (?:little|bit|few|touch|tablespoons?|teaspoons?|cups?|second|third|time))(?: (?!(?:and|or|then|lightly|generously|well|with|until|before|so|to)\b)[^\s.,;:]+){0,6}(?: and (?:the|your) \w+(?= and\b|[.,;]))?)( lightly| generously| well)?(?= and\b| or\b| then\b| before\b| so\b| to\b|[.,;:)]|$)"


def dust_with(m, text, flour="flour"):
    """A FLOUR_VERB match with the flour as a noun: "grease and dust the tin with flour"."""
    if re.search(r"(of|the|more|some|remaining|plain|rice|corn|all|half|with|in|add|into|sifted|free|together) $", text[:m.start()], re.I):
        return m.group(0)                          # "sift the flour, the salt...": a noun already
    how, what = (m.group(1) or m.group(3) or "").strip().lower(), m.group(2)
    new = f"dust {what} well with {flour}" if how == "well" else f"{how + ' ' if how else ''}dust {what} with {flour}"
    return new[0].upper() + new[1:] if m.group(0)[0].isupper() else new


XANTHAN = "helps a gluten-free bake hold together; leave it out if your flour already contains it"
DOUGH_TIP = " Gluten-free dough won't turn stretchy, so knead it only until smooth"
ROLLED = re.compile(r"\broll(?:ed|ing)?\b[^.;]{0,40}\b(?:out|thin\w*|mm|cm|inch|millimet\w+|centimet\w+|rounds?|sheet)\b(?![^.]{0,80}\bmachine\b)|\brolling pin\b", re.I)
# Doughs that only work because of gluten: stretched by hand, pulled into noodles, or folded with butter into layers.
NEEDS_GLUTEN = re.compile(r"\bstretch(?:ed|ing)?\b[^.;]{0,90}\b(?:by hand|translucent|thinly as possible|cloth|onto itself|see[- ]through|strands)\b|\bletter fold\b|\bwindowpane\b", re.I)
# What a recipe says about gluten makes no sense once there is none.
GLUTEN_TALK = [(r" develops gluten(?:,? which|,? and)\b", ""), (r"\bgives the gluten a moment to relax so the dough\b", "lets the dough rest so it"),
               (r"\blet the gluten relax\b", "let the flour soak up the liquid"), (r"; as the gluten develops it tightens, smooths,? and springs back", ", but it turns smooth as you go"),
               (r" and relaxes the gluten so the dough will roll thin without snapping back", " so the dough will roll out without cracking"),
               (r"\bthe second function (?:gluten-free )?flour serves after structural gluten — it acts\b", "it acts"), (r"\bgluten development is the enemy\b", "over-mixing is the enemy"),
               (r" and the gluten relax, giving the batter elasticity without toughness", ""),
               (r"\b(?:very |slightly )?elastic and smooth\b|\bsmooth,? (?:and )?(?:very |slightly )?elastic\b(?!,)", "smooth"), (r"\bsmooth, elastic, and\b", "smooth and"),
               (r"\b(soft|cohesive) and (?:very |slightly )?(?:elastic|stretchy)\b", r"\1"), (r"\buntil (?:very |slightly )?elastic\b|\bto elasticity\b", "until smooth")]


def without_gluten(s):
    for rx, rep in GLUTEN_TALK:
        s = re.sub(rx, rep, s, flags=re.I)
    return s


# Parts of a line's note that describe the food that was swapped out, by the food that takes its place:
# "light" soy sauce, "Chinkiang" vinegar, "Guinness will do", "sliced" almonds that are now sunflower seeds.
_SEED = r"halv|whole|slice|sliver|flak|blanch|peel|skin|shell|piece|kernel|\braw\b|salted|broken|about \d|coarsely-|finely-|almond|nuts?\b|pecan|pistachio|filbert|macadamia|\bor\b|such as|e\.g"
NOT_ITS_NOTE = {
    "tamari": r"^(?:(?:light|dark|premium|superior|sweet|thick|thin|chinese|japanese|mushroom|naturally brewed|salted|regular|all-?purpose) ?)*(?:soya?(?: sauce)?)?$",
    "rice-vinegar": r"vinegar|chinkiang|zhenjiang|black|chinese", "miso": r"bean|sauce|paste|sichuan|sweet|tian|pixian|toban|yellow|brown|black|ferment|spicy", "dry-sherry": r"wine|\bred\b|white|shao|chinese|cooking",
    "rice-noodles": r"noodle|wheat|\begg|ramen|soba|udon|mein|vermicelli|fresh|cooked|chinese|japanese", "quinoa": r"bulg|couscous|wheat|cracked|\bfine\b|medium|coarse|whole|quick|instant|dzavar",
    "brown-rice": r"farro|barley|wheat|spelt|emmer|freekeh|kernel|whole|pearl|grain", "corn-tortillas": r"^(?:(?:flour|wheat|whole[- ]?wheat|wholemeal|white|soft|tortillas?|wraps?) ?)+$",
    "sunflower-seeds": _SEED, "pumpkin-seeds": _SEED, "mixed-seeds": _SEED, "gf-beer": r"guinness|will do|brand|lager|stout|\bale\b", "vanilla": r"almond|essence|extract",
    "gf-flour": r"^(?:(?:all-?purpose|plain|bleached|unbleached|white|maida|bread|strong|cake|pastry|wheat|whole[- ]?wheat|wholemeal|unsifted|enriched|or|and) ?)*(?:flour)?$|try a|^or ",
    "gf-spaghetti": r"^or .*pasta|noodle|^(?:dry |dried )?(?:spaghetti|pasta)(?: pasta)?$", "gf-pasta": r"^or .*pasta|^(?:dry |dried |uncooked )?(?:pasta|noodles?|egg pasta)$|whole[- ]?(?:wheat|grain)", "gf-lasagne": r"noodle|^lasagn[ae]", "gf-pastry": r"pillsbury|store|brand",
    "gf-breadcrumbs": r"^or .*bread ?crumbs|^(?:(?:dry|dried|fine|plain|panko|soft) ?)*(?:bread ?crumbs?)?$", "salami": r"sausage|lap|chinese|cured",
}


def swap_note(new_id, note):
    """The parts of a note that still make sense for the food that takes the old one's place."""
    rx = NOT_ITS_NOTE.get(new_id)
    parts = [p.strip() for p in (note or "").split(";")]
    return "; ".join(p for p in parts if p and not (rx and re.search(rx, p, re.I)))


def make_free_version(recipe, ing_by_id, keep_notes=False):
    """A gluten-free and nut-free version of a recipe, or None if it can't be
    converted sensibly. Optional extras that clash are dropped. `keep_notes`: the
    notes say how to prepare a thing, not what the source called it."""
    ids = {l["id"] for l in recipe["ingredients"] if not l.get("optional")}
    if ids & {"yeast", "sourdough-starter"} and ids & FLOURS:
        return None   # a kneaded yeast dough doesn't survive a flour swap
    total_g = sum((grams_for(l.get("qty"), l.get("unit"), ing_by_id[l["id"]]) or 0)
                  for l in recipe["ingredients"] if not l.get("optional"))
    new_lines, swaps, text_subs, did_gf, did_nf = [], [], [], False, False
    for line in recipe["ingredients"]:
        ing = ing_by_id[line["id"]]
        gl, nt = offending(line, ing)
        if not (gl or nt):
            new_lines.append(dict(line))       # its own copy: rewording one version must not change the other
            continue
        if line.get("optional"):
            did_gf |= gl
            did_nf |= nt
            continue
        if line["id"] in NO_CONVERT:
            return None
        if gl and nt:
            return None
        table = GF_SWAPS if gl else NF_SWAPS
        if line["id"] not in table:
            return None
        if nt:
            g = grams_for(line.get("qty"), line.get("unit"), ing) or 0
            if total_g and g / total_g > NUT_GARNISH_MAX_SHARE:
                return None
        repl, subs, *hint = table[line["id"]]
        did_gf |= gl
        did_nf |= nt
        text_subs += subs
        if repl is None:
            swaps.append((ing["name"], None))
            continue
        r_ing = ing_by_id[repl]
        new = dict(line, id=repl)
        if line.get("unit") not in (None, "g", "kg", "ml", "l", "tsp", "tbsp", "pinch") and line.get("unit") not in (r_ing.get("units") or {}):
            g = grams_for(line.get("qty"), line.get("unit"), ing)
            if g is None:
                return None
            new["qty"], new["unit"] = tidy_grams(g, r_ing)
        new.pop("note", None)
        if hint:
            new["note"] = hint[0]
        elif keep_notes:
            if swap_note(repl, line.get("note")):
                new["note"] = swap_note(repl, line["note"])
        elif line.get("note"):
            new["note"] = f"instead of {line['note']}"
        swaps.append((ing["name"], r_ing["name"]))
        # plain and wholemeal flour both become the one gluten-free blend
        same = next((m for m in new_lines if m["id"] == repl and "qty" in m and "qty" in new and m["unit"] in ("g", "ml", "tsp", "tbsp", "each")
                     and all(m.get(k) == new.get(k) for k in ("unit", "note", "optional", "absorb"))), None)
        if same:
            total = same["qty"] + new["qty"]
            same["qty"] = int(total) if total == int(total) else round(total, 2)
        else:
            new_lines.append(new)
        if line["id"] in WITH_IT and line.get("qty"):
            other, tsp, why = WITH_IT[line["id"]]
            new_lines.append({"id": other, "qty": max(.25, round((grams_for(line["qty"], line.get("unit"), ing) or 18) / 18 * tsp * 4) / 4), "unit": "tsp", "note": why})
    if not (did_gf or did_nf):
        return None
    which = "gluten- & nut-free" if did_gf and did_nf else "gluten-free" if did_gf else "nut-free"
    steps = []
    for s in recipe["steps"]:
        if did_gf:
            s = re.sub(FLOUR_VERB, lambda m, s=s: dust_with(m, s), s, flags=re.I)
        for rx, rep in text_subs:
            s = re.sub(rx, rep, s, flags=re.I)
        steps.append(s)
    low = lambda s: s[0].lower() + s[1:] if s and not s[:2].isupper() else s
    by_new = {}
    for a, b in dict.fromkeys(swaps):
        by_new.setdefault(b, []).append(low(a))
    listed = lambda xs: xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]
    changed = [f"{low(b)} instead of {listed(a)}" if b else f"no {listed(a).replace(' and ', ' or ')}" for b, a in by_new.items()]
    flour = sum(grams_for(l.get("qty"), l.get("unit"), ing_by_id[l["id"]]) or 0 for l in new_lines if l["id"] in ("gf-flour", "gf-self-raising")) if did_gf else 0
    words = " ".join(steps)
    if flour and NEEDS_GLUTEN.search(words):
        return None
    if did_gf:
        steps = [without_gluten(s) for s in steps]
    dough = flour >= 100 and re.search(r"\bdough\b", words, re.I)
    if flour >= 100 and (dough or "oven" in recipe["tools"] and re.search(r"\bbaked?\b|\bbaking (?!powder|soda)", words, re.I)) and "xanthan-gum" not in {l["id"] for l in new_lines}:
        new_lines.append({"id": "xanthan-gum", "qty": max(.25, round(flour / 150) * .25), "unit": "tsp", "optional": True, "note": XANTHAN})
    v = dict(recipe)
    v["id"] = f"{recipe['id']}-{'gfnf' if did_gf and did_nf else 'gf' if did_gf else 'nf'}"
    v["name"] = f"{recipe['name']} ({which})"
    v["description"] = (recipe["description"].rstrip() + " " if recipe.get("description") else "") + \
        (f"This {which} version uses " + ", ".join(changed) + "." if changed else f"This {which} version leaves out the optional extras.") + \
        (DOUGH_TIP + (" and roll it out between two sheets of baking paper." if ROLLED.search(words) else ".")
         if dough and re.search(r"\bknead|\belastic\b", words, re.I) and "gnocchi" not in recipe["name"].lower() else "")
    v["ingredients"] = new_lines
    v["steps"] = steps
    v["convertedFrom"] = recipe["id"]
    v["variants"] = [{"id": recipe["id"], "label": "Original version"}]
    label = {"gluten-free": "Gluten-free version", "nut-free": "Nut-free version"}.get(which, "Gluten- & nut-free version")
    recipe.setdefault("variants", []).append({"id": v["id"], "label": label})
    return v


# Beans that are bought dried and soaked, not in tins: a different thing to buy, with three times the calories.
DRIED = {"kidney-beans": "dried-kidney-beans", "black-beans": "dried-black-beans", "white-beans": "dried-white-beans", "chickpeas": "dried-chickpeas",
         "black-eyed-peas": "dried-black-eyed-peas", "pinto-beans": "dried-pinto-beans", "broad-beans": "dried-broad-beans"}
SOAKS = re.compile(r"(?i)\bsoak\w*\b[^.]{0,60}\b(?:beans?|chick ?peas?|peas)\b[^.]{0,60}\b(?:overnight|hours?|night)\b|\b(?:beans?|chick ?peas?|peas)\b[^.]{0,40}\bsoak\w*\b[^.]{0,40}\b(?:overnight|hours?|night)\b")
BOIL_HARD = "boil hard for 10 minutes before simmering"


def dried_beans(lines, steps):
    """The right beans for a recipe that soaks them, and the warning that dried kidney beans need (raw ones are poisonous)."""
    soaks = any(SOAKS.search(s) for s in steps)
    for l in lines:
        note = l.get("note") or ""
        if l["id"] in DRIED and l.get("unit") not in ("tin", "jar"):
            says_dried = re.match(r"(?i)dried\b(?! or (?:tinned|canned)|, soaked overnight, or cooked)", note) or re.search(r"(?i)\bsoaked\b|(?<!patted )\bdried\b", note)
            if (says_dried and (re.match(r"(?i)dried", note) or not re.search(r"(?i)tinned|canned|cooked", note))) or (soaks and not re.search(r"(?i)tinned|canned|cooked|drained", note)):
                l["id"] = DRIED[l["id"]]
        if l["id"] == "dried-kidney-beans" and "boil hard" not in note:
            l["note"] = "; ".join(x for x in (note, BOIL_HARD) if x)
