"""Turn recipes read from ordinary text (import_wikibooks.py, import_plain.py)
into the app's format, using the strict matcher.

    python tools/convert_text.py        runs the built-in tests

A recipe is only kept if every ingredient is recognised, every main amount can
be turned into a sensible weight, and the result looks like a real portion of
food. Anything doubtful is left out, with the reason in the import report:
for someone with coeliac disease a missing recipe is better than a wrong one.

Weights per cup, piece and packet are in tools/weights.txt.
"""

import re
import sys

from import_common import (BOIL_HARD, DEFAULT_UNIT_GRAMS, DRIED, cooked_in_fat, frying_note, KCAL_RANGE, LIQUIDS, STOCK_CUBES, WEIGHTS, dried_beans, fit_servings, grams_for, guess_cost,
                           infer_tools, mild_chilli, recipe_kcal_per_portion, safety_issue, slugify, spice_level, stock_line)
from ingnorm import norm
from recipe_text import british
from strict_match import BENIGN, CHEESES, HERBS, canon, key_of

LIQUID = LIQUIDS | {"single-cream", "apple-juice", "pineapple-juice", "fruit-juice", "soft-drink", "cider", "oat-milk", "rice-milk",
                    "cream-liqueur", "nut-liqueur", "nut-oil", "palm-oil", "gf-teriyaki", "teriyaki-sauce", "chilli-oil", "marinade",
                    "clam-juice", "sushi-vinegar", "ready-custard", "truffle-oil"}
BOTTLE = {"beer": 330, "gf-beer": 330, "cider": 500, "red-wine": 750, "white-wine": 750, "soft-drink": 330, "coconut-water": 330}
# One of these is easier to picture than its weight, so "1 cup chopped onion" becomes 1 onion.
WHOLE = {"onion", "red-onion", "red-pepper", "green-pepper", "apple", "banana", "tomato", "courgette", "avocado", "mango", "cucumber"}
# Weight before cooking, for foods measured cooked.
COOKED = {"quinoa": .36, "bulgur": .36, "couscous": .4, "barley": .33, "farro": .4, "millet": .33, "wild-rice": .33, "buckwheat": .35,
          "dried-pasta": .45, "spaghetti": .45, "gf-pasta": .45, "gf-spaghetti": .45, "egg-noodles": .45, "rice-noodles": .45,
          "glass-noodles": .4, "soba": .45, "vermicelli-wheat": .45, "yellow-split-peas": .4, "red-lentils": .4, "mung-beans": .4, "urad-dal": .4, "chana-dal": .4, "toor-dal": .4, "moong-dal": .4,
          "adzuki-beans": .4, "soybeans": .45, "polenta": .25, "porridge-oats": .2, "gf-oats": .2, "brown-rice": .4}
DRIED_HERB = {"basil": "dried-basil", "parsley": "dried-parsley", "mint": "dried-mint", "dill": "dried-dill"}
FISH = {"white-fish", "salmon", "mackerel", "tuna-steak"}
CHOCOLATE = {"dark-chocolate", "milk-chocolate", "white-chocolate"}

# Weight of one piece where it depends on the wording: (ingredients, wording, grams).
JOINTS = {"beef-steak", "braising-beef", "venison", "veal", "pork-loin"}
PIECE = [
    ({"beef-steak", "braising-beef"}, r"\brib roast\b|\bprime rib\b", 3200), ({"beef-steak", "braising-beef"}, r"\btenderloin roast\b|\bwhole (?:beef )?tenderloin\b", 1000),
    ({"beef-steak", "braising-beef"}, r"\bbrisket\b", 2000), (JOINTS, r"\broast\b(?! beef)|\bjoint\b(?! of (?:meat|the))", 1400), ({"lamb"}, r"\bracks?\b", 700), ({"lamb"}, r"\bshoulder\b", 1800),
    (FISH, r"\bfillets?|filets?|steaks?|portions?|pieces?", 140),
    ({"white-fish"}, r"\bwhole\b|\bsnappers?\b|\btrouts?\b|\bbass\b|\btilapias?\b|\bbreams?\b|\bmullets?\b|\bfish(?:es)?\b", 400),
    ({"mackerel"}, r"\bsardines?|\bkippers?|\bsmelts?|\bherrings?", 80),
    (CHOCOLATE, r"\bsquares?\b|\bounces?\b", 28), (CHOCOLATE, r"\bbars?\b", 100),
    ({"lobster"}, r"\btails?\b", 150), ({"lamb"}, r"\bchops?|cutlets?", 110), ({"lamb"}, r"\bshanks?", 400), ({"lamb"}, r"\bleg\b", 1800),
    ({"pork-loin"}, r"tenderloins?|fillets?", 450), ({"pork-ribs"}, r"\bracks?|\bslabs?", 900),
    ({"veal"}, r"\bshanks?|\bshins?", 350), ({"duck"}, r"\bwhole\b|^\W*1 ducks?\b|\bducklings?\b", 1800), ({"duck"}, r"\bbreasts?|\blegs?", 220),
    ({"chicken-breast"}, r"\btenders?|\btenderloins?|\bstrips?", 50), ({"chicken-breast"}, r"\bwhole\b", 300),
    ({"chicken-legs"}, r"\bea(?:ch)?\b.*\bthighs? and (?:chicken )?drumsticks?", 260), ({"chicken-legs"}, r"\blarge pieces?\b", 200), ({"chicken-legs"}, r"\bquarters?|\blegs?", 220), ({"chicken-legs"}, r"\bdrumsticks?", 110),
    ({"bread", "rye-bread"}, r"\bloa(?:f|ves)\b", 500), ({"brioche", "gf-bread"}, r"\bloa(?:f|ves)\b", 400),
    ({"little-gem"}, r"\biceberg|\bhead\b", 350), ({"egg-noodles"}, r"\bramen|instant", 85),
    ({"octopus"}, r"\bbaby\b|\bsmall\b", 80), ({"octopus"}, r"\btentacles?", 200), ({"butternut-squash"}, r"\bpumpkins?\b", 2500),
    ({"beef-offal"}, r"\btongues?|\bhearts?", 1400), ({"beef-offal"}, r"\b(?:beef|ox|calf|veal)\b.*\bkidneys?", 500), ({"beef-offal"}, r"\bkidneys?", 80),
    ({"beef-offal"}, r"\bfoot\b|\bfeet\b|\btrotters?", 700), ({"turkey"}, r"\bwings?", 250), ({"turkey"}, r"\bthighs?|\blegs?|\bdrumsticks?", 500), ({"turkey"}, r"\bbreast", 1500),
    ({"yeast"}, r"\bcakes?\b", 7), ({"yeast"}, r"\bfresh|\bcubes?\b", 14),
]
# "8 cabbage leaves", "4 lemon wedges", "32 banana slices": the number counts small pieces, not whole vegetables. Grams each.
COUNTED = re.compile(r"^[^a-z]*(?:about |thin |thick |large |small |medium |whole |fresh |ripe |crisp |long |[a-z]+ ){0,4}?(slice|wedge|leaf|leave|floret|strip|ring|segment)s?\b", re.I)
BITS = {"slice": 15, "wedge": 15, "leaf": 15, "floret": 20, "strip": 20, "ring": 10, "segment": 10}
BIT_OF = {("white-cabbage", "leaf"): 40, ("red-cabbage", "leaf"): 30, ("chinese-cabbage", "leaf"): 35, ("tomato", "slice"): 20, ("banana", "slice"): 8, ("mozzarella", "slice"): 25, ("aubergine", "slice"): 30,
          ("lime", "wedge"): 10, ("lime", "slice"): 6, ("lemon", "slice"): 8, ("cucumber", "slice"): 6, ("pineapple", "slice"): 60, ("pineapple", "ring"): 60, ("onion", "wedge"): 30, ("pork-belly", "strip"): 60}
CUT_UP = re.compile(r"\b(?:cut|sliced|chopped|into|in|with)\b.*|[,;(].*", re.I)
PACKS = [({"egg-noodles"}, r"\bramen|instant", 85), ({"yeast"}, r"\bfresh|\bcubes?\b", 14), ({"chipotle-adobo"}, r"", 200)]
# A sensible amount for one person, for simple dishes that don't give one ("Yam, peeled and sliced"). The app says the amounts were worked out.
PER_PERSON = {"potato": 250, "sweet-potato": 250, "taro": 220, "cassava": 220, "plantain": 180, "corn-cob": 200, "cassava-flour": 75, "eggs": 110, "aubergine": 200, "cauliflower": 200,
              "brussels-sprouts": 120, "chicken-breast": 150, "salmon": 140, "white-fish": 150, "beef-steak": 200, "carrot": 120, "parsnip": 120, "beetroot": 120, "butternut-squash": 200,
              "long-grain-rice": 75, "basmati-rice": 75, "jasmine-rice": 75, "short-grain-rice": 75, "arborio-rice": 80, "dried-pasta": 90, "spaghetti": 90, "red-onion": 60, "banana": 120,
              "bread": 80, "avocado": 80, "asparagus": 125, "green-beans": 120, "broccoli": 150, "beef-offal": 150, "dried-chickpeas": 70, "pinto-beans": 120, "hominy": 100, "fresh-coconut": 100}
# More than this many grams a portion means the line was misread.
MOST = {"red-chilli": 60, "green-chilli": 60, "mild-chilli-powder": 20, "dried-chillies": 40, "scotch-bonnet": 25, "garlic": 45, "ginger": 40, "mixed-herbs": 8, "dried-oregano": 6, "spice-blend": 25, "black-pepper": 10,
        "white-pepper": 6, "chilli-powder": 18, "chilli-flakes": 10, "baking-powder": 10, "bicarb": 8, "yeast": 12, "vanilla": 15, "flavour-extract": 12, "curry-powder": 25,
        "garam-masala": 12, "cinnamon": 12, "paprika": 25, "ground-cumin": 15, "gelatine": 15, "saffron": 1, "food-colour": 15, "sugar": 180, "nutmeg": 4, "cloves": 4,
        "curing-salt": 5, "msg": 8, "salt": 30, "dried-shrimp": 40, "shrimp-paste": 25, "wild-rice": 150, "long-grain-rice": 160, "dried-pasta": 200, "spaghetti": 200, "plain-flour": 260}
# Fine without an amount ("salt", "parsley to garnish", "oil for frying").
TO_TASTE = set("water salt sugar vanilla-sugar honey lemon lime lemon-juice lime-juice butter margarine vegetable-oil olive-oil coconut-oil palm-oil ghee lard coriander parsley mint basil "
               "dill chives spring-onion thyme rosemary sage tarragon chervil bay-leaf red-chilli green-chilli scotch-bonnet garlic ginger icing-sugar cocoa vanilla cinnamon food-colour "
               "soy-sauce tamari parmesan cheddar soured-cream natural-yogurt sesame-seeds plain-flour gf-flour cornflour lettuce-mixed little-gem rocket watercress milk lemon-zest "
               "celery-leaves curry-leaves pandan kaffir-lime-leaves banana-leaves capers olives pickled-jalapenos sriracha maple-syrup golden-syrup black-treacle jam nori kombu wakame corn-husks red-pepper-paste garlic-sauce edible-flowers sweets "
               "breadcrumbs gf-breadcrumbs smoking-wood double-cream ice-cream strawberries raspberries blueberries cherries lemongrass epazote fresh-oregano marjoram garlic-chives "
               "fenugreek-leaves polenta semolina rice-flour vine-leaves pork-fat peanut-oil sesame-oil dark-chocolate glace-cherries coconut brown-sugar palm-sugar sunflower-seeds "
               "pumpkin-seeds almonds walnuts peanuts mixed-nuts pistachios pecans hazelnuts cashews pine-nuts crispy-onions prawn-crackers tortilla-chips poppadoms gherkins "
               "pickled-onions chocolate-sauce caramel-sauce sausage-casings".split())
# In TO_TASTE, but an amount that was given and can't be worked out would spoil the dish.
MATTERS = {"butter", "margarine", "sugar", "brown-sugar", "honey", "plain-flour", "gf-flour", "milk", "double-cream", "dark-chocolate", "cornflour", "polenta", "semolina", "rice-flour", "cocoa"}
FAT = {"vegetable-oil", "olive-oil", "coconut-oil", "lard", "animal-fat", "ghee", "sesame-oil", "pork-fat", "peanut-oil", "shortening", "palm-oil"}
FRYING = re.compile(r"\bfry|\bfried|frying|deep.?fr|shallow", re.I)
OPTIONAL = re.compile(r"\b(to serve|for serving|as (?:a )?garnish|to garnish|for garnish(?:ing)?|garnish|optional(?:ly)?|to finish|for (?:the )?dusting|for sprinkling|for (?:final |the )?decorat\w+|"
                      r"to decorate|as (?:a )?topping|if desired|as desired|to top|for topping)\b", re.I)
# "2 cups flour, plus extra for dusting", "parsley, some reserved for garnish": only the extra is optional, not the flour.
PLUS_EXTRA = re.compile(r"[\s,(;]*(?:\bplus|\band|\bwith|\+)\s+(?:some |a (?:little|few|bit|handful|pinch|dusting|sprinkle) (?:of )?|an? )?(?:more|extra|additional)\b[^,;()]*(?:\([^)]*\))?[^,;()]*|\(\s*plus\b[^)]*\boptional\s*\)", re.I)
RESERVED = re.compile(r"\([^)]*\b(?:more|less|extra)\b[^)]*\)|\b(?:some|half|a few|a little|reserv\w*|remaining|rest|extra|leftover|divided|plus)\b[^,;]{0,40}"
                      r"\b(?:garnish\w*|serv\w+|dusting|toppings?|sprinkling|decorat\w+|finish\w*)\b", re.I)
# "walnuts (toasted if desired)", "tomatoes, optionally skinned", "(use half milk, if desired)": the ingredient itself isn't optional.
HOW = re.compile(r"\b\w+(?:ed|en|ly)\s+(?:if|as)\s+(?:you\s+)?(?:desired|like|wish|prefer\w*)\b|\boptionally\s+(?:\w+ly\s+)?\w+(?:ed|en)\b|\(\s*(?:use|replace|substitute|swap|try|more|less)\b[^)]*\b(?:if|as) (?:you )?(?:desired|like|wish|prefer\w*)[^)]*\)", re.I)
ASIDE = re.compile(r"\(?\boptional(?:ly)?\s*:[^)]*\)?", re.I)          # "flour (optional: try some sorghum flour)"
OPTIONAL_PART = re.compile(r"\boptional|\bas desired|\bto serve\b|^(?:for )?(?:serving|garnish\w*|decorations?|finishing)$|\baccompaniments|^any of the following", re.I)
CHOICE_PART = re.compile(r"\b(?:suggested|possible|favou?rite|other|more|extra|assorted|choice of) toppings\b|\btoppings? (?:ideas|options|suggestions)|\bflavou?r options|\bfillings\b.*\boptions", re.I)


def only_an_extra(text):
    """The line without the part of the food that's kept back ("plus more to serve", "half for garnish")."""
    return RESERVED.sub(" ", PLUS_EXTRA.sub(" ", text))


def is_optional(line, unsafe):
    """Can the dish be made without this? `unsafe`: it contains gluten or nuts, so be sure."""
    text = HOW.sub(" ", only_an_extra(line["text"]))
    if OPTIONAL.search(ASIDE.sub(" ", text) if unsafe else text):
        return True
    part = line.get("part") or ""
    if unsafe and line["qty"] is not None:
        return bool(re.search(r"\boptional|garnish|decorat", part, re.I))
    if line["qty"] is None and not unsafe and re.search(r"\btoppings\b", part, re.I):
        return True                               # a pizza's toppings come with amounts; a porridge's don't
    return bool(OPTIONAL_PART.search(part) or (not unsafe and CHOICE_PART.search(part)))


class Unclear(Exception):
    """The amount can't be worked out."""


# ------------------------------------------------------------------ amounts

def tidy(n, *steps):
    """Round to the step that fits the size: tidy(n, (250, 5), (1000, 10), (None, 50))."""
    for limit, step in steps:
        if limit is None or n < limit:
            return round(n / step) * step or step
    return n


def quarter(n):
    return round(n * 4) / 4 or .25


def half(n):
    return round(n * 2) / 2 or .5


CUT_INTO = re.compile(r"\b(?:cut|sliced|chopped|torn|divided|separated|pounded)\b[^,;()]*?\b(?:in|into)\b[^,;()]*", re.I)


def one_of(iid, unit, ing, text=""):
    """Grams for one of this unit, or None. Wording first, then weights.txt, then the app's own figure."""
    text = CUT_INTO.sub(" ", text)                # "3 chicken breasts, cut into strips" are breasts
    for ids, rx, g in (PIECE if unit == "each" else PACKS if unit == "pack" else []):
        if iid in ids and re.search(rx, text, re.I):
            return g
    importing = WEIGHTS.get(iid, ({}, {}))[1]
    if unit in importing:
        return importing[unit]
    units = ing.get("units") or {}
    if unit in units:
        return units[unit]
    if unit == "cup":
        if ing["storage"] == "spices":
            return units["tsp"] * 48 if "tsp" in units else units.get("tbsp", 7) * 16
        if ing["aisle"] in ("drinks", "spices-sauces") or iid in LIQUID:
            return units.get("tbsp", 15) * 16
        return units["tbsp"] * 16 if "tbsp" in units else 235 if ing["aisle"] == "dairy-eggs" else 140
    return None


def grams_line(g, ing, note=""):
    """A weight in the most natural unit: ml for liquids, spoons for spices, grams otherwise."""
    iid, units = ing["id"], ing.get("units") or {}
    if g <= 0:
        raise Unclear("no amount")
    if iid in LIQUID or ing["aisle"] == "drinks":
        if g < 45:
            n = g / 15
            return (quarter(n), "tbsp", note) if n >= .9 else (quarter(g / 5), "tsp", note)
        return tidy(g, (250, 5), (1000, 10), (None, 50)), "ml", note
    if ing["storage"] == "spices" and g < 60:
        tsp = units.get("tsp", units["tbsp"] / 3 if "tbsp" in units else 2.5)
        if g / tsp < 5:
            return quarter(g / tsp), "tsp", note
        return quarter(g / units.get("tbsp", tsp * 3)), "tbsp", note
    if iid == "garlic":
        return half(g / units["clove"]), "clove", note
    return tidy(g, (20, 1), (250, 5), (1000, 10), (None, 50)), "g", note


EUROPEAN = re.compile(r"austria|german|swiss|swed|dan(?:ish|mark)|norw|finn|dutch|netherland|belgi|sloven|czech|hungar|poland|polish|alban|bulgar|serb|croat|france|french|ital|spain|spanish|venezuel", re.I)


def cups_or_grams(cups, grams, ing, text, origin):
    """(qty, unit) to believe for "1 cup (240 g) rolled oats". Contributors often turned cups into
    grams with one rule for every food (240 g a cup, or 80), so if the two disagree badly the cups
    win, unless the grams look like what the cook really weighed."""
    per = one_of(ing["id"], "cup", ing)
    if ing["id"] in LIQUID or not per or not cups or ing["id"] == "cooked-rice" or {"meat", "fish"} & set(ing["flags"]) or re.search(r"\b(mashed|pur[eé]ed?|cooked)\b", text, re.I):
        return grams, "g"
    ratio, each = grams / (cups * per), grams / cups
    if .66 <= ratio <= 1.5 or (ratio <= 2.5 and EUROPEAN.search(origin or "")):
        return grams, "g"
    if ratio < .66 or 230 <= each <= 242 or 255 <= each <= 259 or each == 120 or grams < 40 or ing["aisle"] == "fruit-veg":
        return cups, "cup"
    if ratio > 2.4:
        raise Unclear("the cups and grams given are far apart")
    return grams, "g"


def amount(qty, unit, ing, text):
    """(qty, unit, words lost on the way such as "4 slices") in the app's units."""
    iid, units = ing["id"], ing.get("units") or {}
    name = ing["name"].lower()
    if iid in STOCK_CUBES:
        made_from = re.search(r"cube|powder|bouillon|granule|\bbase\b|concentrate|maggi|seasoning", text, re.I)
        if unit == "each" and qty <= 12:
            return half(qty), "each", ""
        if unit in ("tsp", "tbsp", "pinch") and made_from:    # bouillon powder: a teaspoon is about half a cube
            return half(qty * {"tsp": .5, "tbsp": 1.5, "pinch": .1}[unit]), "each", ""
        if unit == "pack":
            return half(qty), "each", ""
        if unit == "g" and made_from and qty <= 60:
            return half(qty / 10), "each", ""
        ml = {"g": 1, "ml": 1, "cup": 240, "oz": 29.6, "lb": 454, "tin": 400, "tbsp": 15, "tsp": 5}.get(unit)
        if not ml:
            raise Unclear(f"no size for a {unit} of {name}")
        cubes, note = stock_line(qty * ml)
        return cubes, "each", note

    if unit == "cup" and ing["storage"] == "spices" and qty <= .26:
        qty, unit = qty * 16, "tbsp"
    if unit in ("tsp", "tbsp", "pinch"):
        if unit == "tsp" and qty >= 6:
            qty, unit = qty / 3, "tbsp"
        if unit == "tbsp" and qty > 8:
            return grams_line(qty * (15 if iid in LIQUID else units.get("tbsp") or 15), ing)
        if qty < 1:
            return round(qty * 8) / 8 or .125, unit, ""
        return quarter(qty), unit, ""
    if unit in ("g", "oz", "lb"):
        g = qty * {"g": 1, "oz": 28.35, "lb": 454}[unit]
        if iid in ("eggs", "egg-whites", "egg-yolks") and g >= 15:
            return max(1, round(g / units["each"])), "each", ""
        if iid == "yeast" and (re.search(r"\bfresh|\bcompressed|\bcake\b|\blive\b", text, re.I) or (g >= 20 and not re.search(r"\bdry|\bdried|instant|active|rapid|quick", text, re.I))):
            return grams_line(g / 3, ing, f"or {g:g} g fresh yeast")
        return grams_line(g, ing)
    if unit in ("ml", "cup"):
        ml = qty * (240 if unit == "cup" else 1)
        if iid in LIQUID or ing["aisle"] == "drinks":
            return grams_line(ml, ing)
        per_cup = one_of(iid, "cup", ing)
        if iid in ("spinach", "kale", "swiss-chard", "mustard-greens") and re.search(r"\b(cooked|frozen|thawed|tinned|canned)\b", text, re.I):
            per_cup = 170
        if iid in ("banana", "avocado", "sweet-potato", "potato") and re.search(r"\b(mashed|pur[eé]e\w*|riced)\b", text, re.I):
            per_cup = 230
        if iid == "popcorn" and re.search(r"kernel|unpopped|popping", text, re.I):
            per_cup = 200
        g = ml / 240 * per_cup
        if iid in WHOLE and .4 <= g / units["each"] <= 6:
            return half(g / units["each"]), "each", ""
        if iid in ("eggs", "egg-whites", "egg-yolks"):
            return max(1, round(g / units["each"])), "each", ""
        return grams_line(g, ing)

    if unit == "stick" and iid in ("butter", "margarine", "shortening"):
        return grams_line(qty * 113, ing)
    if unit == "stick" or (unit == "leaf" and iid in ("bay-leaf", "kaffir-lime-leaves", "curry-leaves", "banana-leaves", "corn-husks", "pandan", "vine-leaves", "gelatine")):
        unit = "each"
    if unit == "cm" and iid in ("butter", "margarine", "lard", "ghee"):
        return grams_line(15 * max(1, round(qty / 2.5)), ing)
    if unit == "cm":
        if iid in ("cinnamon-stick", "lemongrass"):
            return max(1, round(qty / (7.5 if iid == "cinnamon-stick" else 15))), "each", ""
        per = {"cucumber": 12, "leek": 10, "daikon": 25, "ginger": 5, "galangal": 5, "turmeric": 5, "fresh-turmeric": 5, "kombu": 0.5}.get(iid)
        if not per:
            raise Unclear(f"a length of {name}")
        return grams_line(qty * per, ing, f"a {qty:g} cm piece")
    if unit == "each":
        bit = COUNTED.match(CUT_UP.sub("", text)) if ing["aisle"] == "fruit-veg" or iid in CHEESES | {"pork-belly", "preserved-lemon"} else None
        if bit and iid not in HERBS and iid not in ("garlic", "vine-leaves", "banana-leaves", "asparagus"):
            word = {"leave": "leaf"}.get(bit.group(1).lower(), bit.group(1).lower())
            g, said = qty * BIT_OF.get((iid, word), BITS[word]), f"{qty:g} {'leaves' if word == 'leaf' and qty > 1 else word + 's' * (qty > 1)}"
            whole = one_of(iid, "each", ing) or 0
            if whole > 3 * g / qty:
                return (half(g / whole), "each", said) if whole <= 300 and iid not in CHEESES else grams_line(g, ing, said)
        if iid == "garlic":
            unit = "clove"
        elif iid in HERBS and "each" not in units:
            return max(1, round(qty)), "sprig", ""
    if unit == "clove" and "clove" not in units:
        raise Unclear(f"cloves of {name}")
    if unit == "handful" and iid in ("sugar", "salt", "plain-flour"):
        raise Unclear(f"a handful of {name}")
    if unit == "sprig" and iid not in HERBS and ing["storage"] != "spices" and ing["aisle"] != "fruit-veg":
        raise Unclear(f"sprigs of {name}")
    if iid in BOTTLE and unit in ("pack", "each", "tin"):
        return grams_line(qty * BOTTLE[iid], ing)

    per = one_of(iid, unit, ing, text)
    shown = units.get(unit, DEFAULT_UNIT_GRAMS.get(unit))
    if per is None and unit in ("sprig", "handful", "clove"):
        per = shown
    if per is None and unit == "leaf" and ing["aisle"] == "fruit-veg":
        per = .5
    if per is None and unit == "each" and ing["storage"] == "spices" and re.search(r"\bseeds?\b|\bpods?\b|\bstrands?\b", text, re.I):
        return (1, "pinch", f"{qty:g} seeds") if qty <= 12 else (.25, "tsp", f"{qty:g} seeds")
    if per is None:
        raise Unclear(f"no weight for {'one' if unit == 'each' else 'a ' + unit + ' of'} {name}")
    if per == shown and unit != "pack":                    # the app knows this unit
        if unit in ("leaf", "sprig"):
            return max(1, round(qty)), unit, ""
        return half(qty) if qty > .3 else quarter(qty), unit, ""
    word = {"each": "", "pack": "packet"}.get(unit, unit)
    if word and qty > 1:
        word = {"leaf": "leaves", "bunch": "bunches"}.get(word, word + "s")
    if ing["storage"] == "spices" and per * qty < 3:
        return grams_line(per * qty, ing)
    return grams_line(per * qty, ing, f"{qty:g} {word}" if word else f"about {qty:g}")


# ------------------------------------------------------------------ wording

RISK_GLUTEN = re.compile(r"\b(wheat\w*|flour|barley|rye|malt\w*|spelt|semolina|couscous|bulgh?[au]r|bulger|bread\w*|crumbs?|panko|soy(?:a)? sauce|shoyu|beer|ale|lager|stout|seitan|noodles?|"
                         r"pasta|macaroni|spaghetti|vermicelli|pastry|dough|biscuits?|cookies?|crackers?|graham|croutons?|farro|freekeh|udon|ramen|orzo|gnocchi|filo|phyllo|tortillas?|"
                         r"pitt?as?|naan|roti|buns?|brioche|cakes?|muffins?|stuffing|gravy|soup|teriyaki|hoisin|cereal|granola|oats?|oatmeal|batter\w*|breaded|cones?|wafers?|pretzels?|"
                         r"doughnuts?|croissants?|bagels?|baguettes?|suet|imitation|surimi|matzo\w*|dumplings?|wontons?|licou?rice|liquorice|tempura|marmite|vegemite)\b", re.I)
RISK_NUT = re.compile(r"\b(nuts?|peanuts?|groundnuts?|almonds?|walnuts?|pecans?|cashews?|pistachios?|hazelnuts?|filberts?|macadamias?|marzipan|praline|nutella|pesto|satay|"
                      r"amaretto|amaretti|frangelico|pignoli\w*|pine ?nuts?|chestnuts?|lupin\w*)\b", re.I)
OK_GLUTEN = re.compile(r"corn ?flour|(?:rice|potato|tapioca|corn|gram|chickpea|cassava|glass|teff|soy|buckwheat|coconut|masa|almond|sorghum|millet) (?:flour|noodles?|crackers?|cakes?|vermicelli)|"
                       r"corn tortillas?|(?:gluten|wheat).?free(?: \w+)?|soup (?:spoons?|bones?|bowls?)|(?:muffin|cake|loaf|bread) (?:tins?|pans?|machine|maker)|bread(?:fruits?)|"
                       r"ginger ale|root beer|ginger beer|gravy beef|spaghetti squash|(?:arrowroot|hazelnut|walnut|pecan|pistachio|tiger ?nut|plantain|yam|banana|quinoa|amaranth|lentil|coconut) flours?|"
                       r"cassava couscous|(?:cakes?|cubes?) (?:of )?(?:fresh |compressed |live )*yeast|(?:pasta|noodle) (?:cooking )?water|ph[oở] noodles?", re.I)
OK_NUT = re.compile(r"coconuts?|nutmeg|butternut|water chestnuts?|chestnut (?:button )?mushrooms?|(?:almond|walnut|hazelnut|nut)s?[ -](?:shaped|sized?)|palm nuts?|size of (?:a |an )?\w+|"
                    r"(?:nut|peanut).?free(?: \w+)?|ginger ?nuts?(?: biscuits?)?|(?:pea)?nut oil[- ]free", re.I)
# "butter for the pastry": what it's for, not what it is.
PURPOSE = re.compile(r"\b(?:for|to)\b(?: [\w-]+){0,5}? (?:dough|pastry|crust|batter|gravy|soup|stuffing|cakes?|muffins?|noodles?|pasta|dumplings?|bread|crumbs?|cookies|biscuits?|"
                     r"tortillas?|buns?|cones?|wafers?|crackers?|wontons?|wrappers?|breading|batter|pancakes?|toast|croutons?)\b.*", re.I)
CHOICE = re.compile(r"[\s,(;/]*\b(?:(?:and/)?or|instead|alternatively|substitut\w*|such as|e\.g\.?|for example|you (?:can|could|may)(?: also)?|can (?:also )?be|may (?:also )?be|try|"
                    r"if (?:you )?(?:can't|cannot|don't|not|using)\b)\b[^;)]*|[^;(]*\b(?:can|will|may|could|would)(?: also)? (?:work|do|be (?:used|substituted)|substitute)\b[^;)]*", re.I)
PROPER = set("parma scotch italian greek thai chinese japanese indian mexican french spanish worcestershire dijon cajun roma granny monterey english american korean irish jamaican "
             "nigerian ethiopian turkish danish dutch german swiss philadelphia bramley yukon tabasco marsala madeira arborio basmati kalamata medjool cornish welsh vietnamese cameroon "
             "szechuan sichuan maris king burgundy chianti shaoxing kashmiri hungarian vidalia maldon himalayan aleppo anaheim persian ceylon maggi knorr portuguese polish russian "
             "lebanese moroccan egyptian belgian norwegian swedish canadian texas brussels savoy napa romano asiago".split())
SKIP_NOTE = {"divided", "see note", "see notes", "note", "to taste", "each", "about", "or to taste", "or more to taste", "as needed", "recipe", "or more", "or so", "approximately", "or as needed",
             "plus more", "plus extra", "optional", "total", "weight", "in total", "each time", "separated use", "or more as needed", "i use", "per person", "such as", "of your choice", "your choice",
             "any kind", "any type", "any", "if needed", "if using", "as required", "as desired", "if desired", "to serve", "for serving", "drained weight"}
# Adjectives worth keeping in the note; the rest ("fresh", "good", "standard") say nothing useful.
TELLING = {canon(w) for w in "toasted roasted boiled cooked mashed ripe lean young baby frozen hot sweet mild wild whole thick thin dark light warm lukewarm cold boiling chilled softened melted large small "
           "chopped minced crushed sliced diced cubed grated shredded beaten crumbled peeled skinless boneless extra bone heaped raw unsweetened unsalted salted smoked drained rinsed soaked sifted red green "
           "yellow white black dry ground cracked coarse fine finely roughly thinly freshly squeezed halved quartered pitted seedless unwaxed stale leftover plump firm soft crisp hulled split skin".split()}
COLOURS = {"red", "green", "yellow", "white", "black", "dry", "ground", "whole", "fine", "sweet", "coarse", "light", "freshly", "thick", "extra", "large"}
PLAIN = {"sugar", "salt", "water", "plain-flour", "strong-flour", "milk", "cornflour", "vegetable-oil", "olive-oil", "white-wine-vinegar", "black-pepper", "white-pepper", "eggs", "butter", "vanilla",
         "baking-powder", "bicarb", "icing-sugar", "mayonnaise", "natural-yogurt", "tomato-puree", "chopped-tomatoes", "tomato-passata"}


# Words that add nothing once the ingredient is named.
OBVIOUS = {"cornflour": "corn flour starch", "chopped-tomatoes": "diced chopped crushed can tin", "gf-chicken-stock": "broth bouillon", "gf-beef-stock": "broth bouillon",
           "gf-veg-stock": "broth bouillon", "fish-stock": "broth bouillon", "stock-cubes-gf": "broth bouillon", "prawns": "shrimp", "king-prawns": "shrimp", "beef-mince": "ground beef",
           "pork-mince": "ground", "bicarb": "baking soda", "courgette": "zucchini", "aubergine": "eggplant", "coriander": "cilantro", "gram-flour": "chickpea besan", "eggs": "chicken hen"}


MEASURE = re.compile(r"(?:[\d.,/×x~≈–\-\s½¼¾⅓⅔⅛]|\b(?:g|kg|ml|l|oz|ounces?|lbs?|pounds?|cups?|tbsp|tsp|tablespoons?|teaspoons?|sticks?|inch(?:es)?|cm|mm|fl|fluid|heap(?:ed|ing)|level|scant|about|approx\w*|or|of|in|total|ea|each|pints?|quarts?|litres?|grams?)\b\.?)+", re.I)
CHATTY = re.compile(r"\bI\b|\bI'|\b(?i:my|we|our|me)\b")
# Names that would trip the older word check although nothing is wrong with them.
RENAME = [(re.compile(r"\b(?:chicken|duck|hen'?s?|quail|goose|turkey)(?:'s)? (?=(?:\w+ )?eggs?\b)", re.I), ""), (re.compile(r"\bginger ?nuts?\b", re.I), "ginger biscuits"),
          (re.compile(r"\bph[oở] noodles?\b", re.I), "rice noodles"), (re.compile(r"\b(?:arrowroot|yam|plantain|banana|quinoa|amaranth|lentil) flour\b", re.I), "cassava flour"),
          (re.compile(r"\bpalm ?nuts?\b", re.I), "palm"), (re.compile(r"\btiger ?nuts?\b", re.I), "chufa"), (re.compile(r"\bspaghetti squash\b", re.I), "squash"),
          (re.compile(r"\b(beef|meat|pork|chicken) (substitute|alternative|replacement)\b", re.I), r"vegan \1")]


def plain_name(text):
    for rx, new in RENAME:
        text = rx.sub(new, text)
    return text


def risky(text, gluten_ok, nuts_ok):
    """A gluten or nut word that the ingredient doesn't account for, or None."""
    m = None if gluten_ok else RISK_GLUTEN.search(OK_GLUTEN.sub(" ", text))
    m = m or (None if nuts_ok else RISK_NUT.search(OK_NUT.sub(" ", text)))
    return m.group(0) if m else None


def carries(ids, by):
    """(some of these contain gluten or say "check the label", some contain nuts)."""
    ings = [by[i] for i in ids]
    return (any("gluten" in i["allergens"] or i.get("checkLabel") for i in ings),
            any({"nuts", "peanuts", "lupin"} & set(i["allergens"]) or "pine-nut" in i["flags"] for i in ings))


def split_line(line, pick, matcher):
    """The name that's used, the other choices offered, and the rest of the words:
    "butter, coconut oil, or lard, melted" -> butter / [coconut oil, lard] / [melted]."""
    parts = [p.strip() for p in line["raw"].split(",") if p.strip()] or [line["raw"]]
    after = line["raw"].partition(",")[2].strip()
    rest = [n.strip() for n in line["note"].split(";") if n.strip() and n.strip() != after]
    last = max((n for n, p in enumerate(parts) if n and re.match(r"(?:and/)?or\s", p, re.I) and matcher.segment(re.sub(r"^(?:and/)?or\s+", "", p, flags=re.I))[0]), default=0)
    choices, words = parts[:last + 1], parts[last + 1:]
    choices = [c.strip() for p in choices for c in re.split(r"(?:^|\s+)(?:and/)?or\s+", p, flags=re.I) if c.strip()]
    used = (pick if pick and len(choices) > 1 else choices[0]).strip()
    mine = set(norm(used).split())
    others = [c for c in choices if len(choices) > 1 and not set(norm(c).split()) <= mine and norm(c)]
    return used, others, words + rest


PARTS_OF_ONE = {"125": "⅛", "25": "¼", "5": "½", "75": "¾"}
AS_FRACTION = re.compile(r"(?<![\d.])(\d+)\.(125|25|5|75|333*|66*7)(?!\d)(?!\s*(?:%|(?:cm|mm|g|kg|ml|l|litres?)\b))")


US_AGAIN = re.compile(r"[\d.]+ ml / [\d.]+ US (?:tbsp|tsp|cups?|fl ?oz)", re.I)      # the same amount once more: "36 ml / 2.4 US tbsp"


def note_for(used, others, words, ing, several):
    """The small print under an ingredient: the source's own name for it when
    ours is more general, how to prepare it, and any safe alternative."""
    g_ok = "gluten" in ing["allergens"]
    n_ok = bool({"nuts", "peanuts"} & set(ing["allergens"])) or "pine-nut" in ing["flags"]
    name = re.sub(r"\([^)]*\)|\d+(?:\.\d+)?\s*%", " ", used)
    name = re.split(r"\b(?:for|to taste|to serve|to garnish|as needed|if needed|until|such as|preferably|about)\b", name)[0]
    name = re.sub(r"\s+", " ", british(name)).strip(" .;:-*")
    ours = {canon(w) for w in re.findall(r"[^\W\d_]+", ing["name"].lower())}
    if ing["id"] in CHEESES:
        ours.add("cheese")
    if "meat" in ing["flags"]:
        ours.add("meat")
    if ing["id"] in HERBS | {"garlic"} or ing["storage"] == "spices":
        ours |= {canon(w) for w in "clove cloves leaf leaves sprig ground powder fresh dried seed pod".split()}
    ours |= {canon(w) for w in OBVIOUS.get(ing["id"], "").split()}
    extra = [w for w in re.findall(r"[^\W\d_][\w'-]*", name) if canon(w.lower()) not in ours and w.lower() not in ("of", "a", "an", "the", "and", "in", "with")]
    bits = []
    if extra and not several:
        if all(canon(w.lower()) in BENIGN for w in extra):
            keep = [w.lower() for w in extra if canon(w.lower()) in TELLING and not (ing["id"] in PLAIN and w.lower() in COLOURS)]
            if keep:
                bits.append(" ".join(keep))
        else:
            name = re.sub(r"^(?:(?:a|an|the|some|of|fresh|good|quality|organic|your|favou?rite)\s+)+", "", name, flags=re.I)
            first = name.split()[0].lower() if name else ""
            bits.append(name if first in PROPER or name[1:2].isupper() else name[:1].lower() + name[1:])
    state = re.search(r"\b(dried|ground|rubbed|fresh|frozen)\b", name, re.I)
    if state and ing["id"] in HERBS and not re.search(r"fresh|dried", ing["name"], re.I) and not bits:      # thyme, sage: dried or fresh?
        bits.append(state.group(1).lower())
    offer = [british(o).strip(" *") for o in others if not risky(o, g_ok, n_ok) and not CHATTY.search(o)]
    if offer:
        bits.append("or " + " or ".join(offer))
    own = {canon(w) for w in re.findall(r"[^\W\d_]+", ing["name"].lower())}
    for part in words:
        part = re.sub(r"\s+", " ", british(part)).strip(" .,;*")
        if {canon(w) for w in re.findall(r"[^\W\d_]+", part.lower())} <= own:
            continue                              # "corn flour (cornstarch)" under Cornflour
        part = re.sub(r"^(?:optional|and|plus)\b[\s,]*|[\s,(]*\boptional\)?$", "", part, flags=re.I).strip(" .,;")
        cut = CHOICE.search(part)
        if cut and risky(cut.group(0), g_ok, n_ok):   # an unsafe alternative is dropped, not just flagged
            part = (part[:cut.start()] + part[cut.end():]).strip(" .,;(")
        if len(part) < 3 or part.lower() in SKIP_NOTE or CHATTY.search(part) or MEASURE.fullmatch(part) or re.fullmatch(r"[\W\d]*(?:\w{1,3})?", part) or re.search(r"https?:|www\.|\bsee\b|\brecipe\b|\babove\b|\bbelow\b", part, re.I):
            continue
        said = set(re.findall(r"\w+", "; ".join(bits).lower()))
        if part.lower() not in "; ".join(bits).lower() and not (len(part.split()) > 2 and set(re.findall(r"\w+", part.lower())) <= said) and not US_AGAIN.fullmatch(part):
            bits.append(part)
    note = AS_FRACTION.sub(lambda m: (m.group(1) if m.group(1) not in (None, "0") else "") + (PARTS_OF_ONE.get(m.group(2)) or ("⅓" if m.group(2)[0] == "3" else "⅔")), "; ".join(bits))
    note = re.sub(r"([\d½¼¾⅓⅔⅛]) -(?=inch|cm\b|mm\b)", r"\1-", note)
    if note.count("(") != note.count(")"):
        note = re.sub(r"[()]", "", note)
    if len(note) > 140:
        note = note[:137].rsplit(" ", 1)[0].rstrip(" ,;(") + "…"
    return note


def tidy_steps(steps):
    """Drop empty and closing lines, and split very long paragraphs at a full stop."""
    out = []
    for s in steps:
        s = re.sub(r"\s+", " ", s).strip(" *#")
        s = re.sub(r"(?<=\w)\*(?=[.,;:)\s]|$)", "", s)                          # a footnote mark with no footnote
        s = re.sub(r"([\d½¼¾⅓⅔⅛]) -(?=inch|cm\b|mm\b)", r"\1-", s)
        s = re.sub(r"\b(serve|let|transfer) the (?=(?:hot|warm)\b[,.]|cool down\b|to an? )", r"\1 it ", s, flags=re.I)      # a word missing in the source
        s = re.sub(r"\s+([,.;:!?])", r"\1", re.sub(r"\(\s*\)", "", s))
        s = re.sub(r"^(?:step )?\d+\s*[.):]\s+", "", s, flags=re.I)
        if len(s) < 4 or re.match(r"(?i)^(?:enjoy|bon app\w+|serves?\b.{0,12}$|yields?\b|makes \d+)[\w\s]{0,20}[.! ]*$", s):
            continue
        while len(s) > 420:
            cuts = [m.end() for m in re.finditer(r"[.!?)]\s+(?=[A-Z])", s[:400])]
            cuts = [c for c in cuts if c > 120]
            if not cuts:
                break
            out.append(s[:cuts[-1]].strip())
            s = s[cuts[-1]:].strip()
        out.append(s)
    return out


# ------------------------------------------------------------------ lines

BONELESS = re.compile(r"\b(?:boneless|de-?boned|boned|bones?(?:/skin)? removed|fillets?|minced?|ground|shredded|cooked|poached|boiled|leftover|roast|roasted|diced?|cubes?|cubed|strips?|chunks?|curry|sliced?|bite[- ]sized?)\b", re.I)
ON_BONE = re.compile(r"\bbone[- ]in\b|\b(?:on|through|to) the bones?\b|\bdrumsticks?\b|\blegs?\b|\bquarters\b|\b(?:chicken|serving) (?:pieces|parts|joints|portions)\b|\bpieces of chicken\b", re.I)
NAMED_BEANS = [(r"\b(?:white|cannellini|butter|navy|haricot|lima|northern)\b", "white-beans"), (r"\bblack[- ]eyed\b", "black-eyed-peas"), (r"\bkidney\b|\bred beans?\b", "kidney-beans"),
               (r"\bblack beans?\b", "black-beans"), (r"\bpinto\b", "pinto-beans")]
NAMED_MEATS = [(r"\bbeef\b|\bsteaks?\b", "braising-beef"), (r"\blamb\b|\bmutton\b|\bgoat\b", "lamb"), (r"\bchicken\b", "chicken-thighs"), (r"\bpork\b", "pork-loin"), (r"\bprosciutto\b", "cured-ham")]


def first_named(table, text):
    """The food that the text names first, or None."""
    found = [(m.start(), iid) for rx, iid in table for m in [re.search(rx, text)] if m]
    return min(found)[1] if found else None


def right_form(ing, line, raw, by):
    """The same food in the form the line means: dried beans, a whole chicken, tinned tomatoes."""
    iid, qty, unit = ing["id"], line["qty"], line["unit"]
    low = line["text"].lower()
    name = raw.lower().split(",")[0]
    as_bought = re.sub(r"\b(?:cut|chopped|jointed|divided|separated|portioned|broken)\b[^,;]*|[^,;(]*\b(?:removed|discarded|trimmed)\b", " ", re.split(r"\bor\b", low)[0])      # "1 chicken, cut into pieces" is a whole one
    grams = (qty or 0) * {"g": 1, "kg": 1000, "lb": 454, "oz": 28.35}.get(unit, 0)
    if iid in DRIED_HERB and re.search(r"\bdried|\bdry\b|\bflakes?\b", raw.lower()) and not re.search(r"\bfresh", raw.lower()):
        return by[DRIED_HERB[iid]]
    if iid in DRIED and re.search(r"\b(dried|dry|uncooked|soak\w*)\b", low) and not re.search(r"\b(tins?|tinned|cans?|canned|cooked|fresh|frozen|jar|drained)\b", low):
        return by[DRIED[iid]]
    if iid in ("chicken-thighs", "chicken-breast") and qty and re.search(r"\bchickens?\b", name) and ((unit == "each" and qty <= 3) or re.search(r"\bwhole\b", low)) \
            and not re.search(r"thigh|leg|drum|breast|wing|cube|strip|tender|meat|cooked|shredded|boneless|minced|fillet|quarter|piece", as_bought):
        return by["whole-chicken"]
    if iid == "chicken-legs" and (re.search(r"\bboneless|\bcooked\b|\bboned\b", low) or unit == "cup"):
        return by["chicken-thighs"]
    if iid == "chicken-thighs" and not re.search(r"\bboneless|\bcooked\b|\bminced?\b", low):
        if re.search(r"\bbreasts?\b", low) and not re.search(r"thigh|\bleg|drum|wing", low):
            return by["chicken-breast"]
        if re.search(r"\bpoussins?\b|\bwhole$", low) or grams >= 1000 and not BONELESS.search(low) and not ON_BONE.search(low) and not re.search(r"thigh|wing", low):
            return by["whole-chicken"]            # "1.4 kg chicken, in pieces"
        if ON_BONE.search(low) or grams and not BONELESS.search(low) and re.search(r"^\W*chicken\b[^a-z]*(?:[a-z-]+, )?in pieces", low):
            return by["chicken-legs"]
    if iid in ("white-beans", "dried-white-beans"):      # "2 cups dried beans (kidney beans or black-eyed peas)"
        named = first_named(NAMED_BEANS, low)
        if named and named != "white-beans":
            return by[named if iid == "white-beans" else DRIED[named]]
    if iid == "braising-beef" and re.search(r"\bmeats?\b", low) and first_named(NAMED_MEATS, low):      # "500 g meat (lamb or beef)"
        return by[first_named(NAMED_MEATS, low)]
    if iid == "tinned-tuna" and re.search(r"\bfresh\b|\bsteaks?\b|\bin one piece\b", low) and not re.search(r"\btin|\bcan", low):
        return by["tuna-steak"]
    if iid == "dried-oregano" and re.search(r"\bfresh\b", low) and not re.search(r"\bdried\b|\bdry\b", low):
        return by["fresh-oregano"]
    if iid == "red-chilli" and re.search(r"\bgreen\b", low) and not re.search(r"\bred\b", low):
        return by["green-chilli"]
    if iid == "red-pepper" and re.search(r"\bgreen\b", low) and not re.search(r"\bred\b|\byellow\b|\borange\b|\bany\b", low):
        return by["green-pepper"]
    if iid == "long-grain-rice" and re.search(r"\b(?:short|medium|round)[- ]grain|\bpudding rice\b", low) and not re.search(r"\blong[- ]grain", low):
        return by["short-grain-rice"]
    if iid == "mixed-herbs" and grams >= 10 and not re.search(r"\bdried\b|\bdry\b", low):
        return by["parsley"]                      # 20 g of "herbs" is a fresh bunch
    if iid == "turmeric" and re.search(r"\blea(?:f|ves)\b", low):
        return by["turmeric-leaf"]
    if iid == "turmeric" and re.search(r"\bfresh\b", re.split(r"\bor\b", low)[0]):
        return by["fresh-turmeric"]
    if iid.endswith("rice") and iid != "cooked-rice" and re.search(r"(?<!un)(?<!pre)(?<!un-)(?<!pre-)\bcooked\b(?! (?:according|as|following|per|until|in|with|for)\b)", line["raw"].lower()):
        return by["cooked-rice"]
    if iid in ("lentils-brown", "red-lentils") and (unit == "tin" or re.search(r"\b(canned|tinned)\b", raw.lower())):
        return by["tinned-lentils"]
    if iid == "tomato" and (unit == "tin" or re.search(r"\b(canned|tinned|cans?|tins?)\b", re.split(r"\bor\b", raw.lower())[0])):
        return by["chopped-tomatoes"]
    if iid == "cinnamon" and (unit in ("stick", "each", "cm") or re.search(r"\bsticks?\b|\bbark\b", low)):
        return by["cinnamon-stick"]
    if iid == "coconut" and (unit == "each" or re.search(r"\bfresh\b|freshly|\bwhole\b|\bfrozen\b", low)) and not re.search(r"desiccated|dried|dry|flake|powder|sweetened", low):
        return by["fresh-coconut"]
    if iid == "polenta" and re.search(r"\bcorn ?starch\b", low):
        return by["cornflour"]                    # "corn flour (cornstarch)"
    if iid == "polenta" and re.search(r"\bmasa\b|\bnixtamal", low):
        return by["masa-harina"]                  # "instant corn flour (masa harina)"
    if iid == "polenta" and re.search(r"\bharina ?pan\b|\bp\.?a\.?n\b|\bpre-?cooked\b|\barepa", low):
        return by["masarepa"]
    if iid == "polenta" and re.search(r"\bcorn ?flour\b", low) and unit in ("tsp", "tbsp", "pinch") and qty and qty <= 4:
        return by["cornflour"]                    # by the spoon, "corn flour" is the thickener
    if iid == "soft-drink" and re.search(r"^\W*soda\b", name) and unit in ("tsp", "pinch", "tbsp"):
        return by["bicarb"]
    if iid == "tomato-puree" and qty and not re.search(r"paste|concentrat", low):
        ml = qty * {"cup": 240, "oz": 28.35, "tin": 400, "g": 1, "ml": 1}.get(unit, 0)
        if ml > 150:                              # American "tomato purée" by the cup is passata
            return by["tomato-passata"]
    return ing


FIRST_WORDS = re.compile(r"^((?:(?:bone|skin)[- ](?:in|on|off)|boneless|skinless)(?:\s*(?:,|and\b|&)\s*|\s+))+(?=[a-z])", re.I)
PER_HEAD = re.compile(r"\b(?:per|(?:for )?each) (?:person|serving|portion|head|diner)\b", re.I)


TRACE = None      # set to a list to record what every source line became (for checking by eye)


def build_lines(src, matcher, by):
    """(lines, amounts that had to be estimated, None) or (None, None, reason)."""
    lines, missing, guessed = [], [], 0
    portions = src.get("servings") or 4
    for l in src["lines"]:
        raw, text = l["raw"].strip(), l["text"].strip()
        if not raw and not text:
            continue
        first = FIRST_WORDS.match(raw)
        if first:                                 # "bone-in, skin-on chicken thighs, chopped" -> "chicken thighs, bone-in and skin-on, chopped"
            after = raw.partition(",")[2].strip()
            how = " and ".join(w.lower() for w in re.findall(r"(?:bone|skin)[- ](?:in|on|off)|boneless|skinless", first.group(0), re.I))
            food, comma, rest = raw[first.end():].partition(",")
            raw = f"{food}, {how}{comma}{rest}"
            l = dict(l, raw=raw, note="; ".join(x for x in (n.strip() for n in l["note"].split(";")) if x and x != after))
        ids, problem, pick = matcher.match(raw)
        if problem:
            return None, None, f"ingredient not fully recognised: {text[:90]} ({problem[:60]})"
        if not ids:
            continue                              # foil, skewers, "toppings of your choice"
        ing = right_form(by[ids[0]], l, pick or raw, by)
        ids = [ing["id"]] + [i for i in ids[1:] if i != ing["id"]]
        used, others, words = split_line(l, pick, matcher)
        if len(ids) > 1:                          # "parsley, tomatoes, feta": the others get their own lines
            words = [w for w in words if matcher.segment(re.sub(r"^and\s+", "", w))[0] not in ids[1:] and "," not in w]

        # Two separate safety checks: the older one on the name, and any gluten or nut word left in the line
        # once "or ..." alternatives and "for the dough" are taken out.
        issue = safety_issue(plain_name(used), ids, by)
        if issue:
            return None, None, f"safety check ({issue}): {text[:90]}"
        g_ok, n_ok = carries(ids, by)
        word = None if ids == ["water"] else risky(PURPOSE.sub(" ", CHOICE.sub(" ", " ; ".join([used] + words))), g_ok, n_ok)
        if word:
            return None, None, f"safety check (says '{word}'): {text[:90]}"

        qty, unit, low = l["qty"], l["unit"], text.lower()
        unsafe = any("gluten" in by[i]["allergens"] for i in ids) or n_ok
        optional = is_optional(l, unsafe)
        if optional and ing["aisle"] == "meat-fish" and not re.search(r"\boptional|garnish|to serve", f"{text} {l.get('part') or ''}", re.I):
            optional = False                      # "a whole chicken, or parts as desired" is still the main ingredient
        if ing["id"] == "whole-chicken" and qty is None:
            qty, unit = 1, "each"
        if qty is not None and PER_HEAD.search(text):
            qty *= portions
            guessed += not src.get("servings")
        line, lost = {"id": ing["id"]}, ""
        matters = not optional and (ing["id"] not in TO_TASTE or ing["id"] in FAT or ing["id"] in MATTERS)
        if qty is not None:
            try:
                if l.get("cups") and unit == "g":
                    qty, unit = cups_or_grams(l["cups"], qty, ing, text, f"{src.get('origin')} {src.get('cuisineRaw')}")
                if ing["id"] in COOKED and re.search(r"(?<!un)(?<!pre)(?<!-)\bcooked\b", used.lower()) and unit in ("cup", "g", "ml", "oz", "lb"):
                    qty, lost = qty * COOKED[ing["id"]], "weight before cooking"
                    used = re.sub(r"(?i)\bcooked\b\s*", "", used)
                q, u, words_lost = amount(qty, unit, ing, text)
                line["qty"], line["unit"] = int(q) if q == int(q) else round(q, 3), u
                lost = "; ".join(x for x in (words_lost, lost) if x)
            except Unclear as why:
                if matters:
                    return None, None, f"amount unclear: {text[:90]} ({why})"
        elif not optional and ing["id"] in PER_PERSON and not (ing["id"] == "eggs" and len(src["lines"]) > 5):
            line["qty"], line["unit"], _ = grams_line(PER_PERSON[ing["id"]] * portions, ing)
            if ing["id"] == "eggs":
                line["qty"], line["unit"] = 2 * portions, "each"
            guessed += 1
        elif not optional and ing["id"] not in TO_TASTE and ing["aisle"] != "spices-sauces" and ing["storage"] != "spices":
            missing.append(text)
        if optional and "gluten" in ing["allergens"] and (grams_for(line.get("qty"), line.get("unit"), ing) or 0) > 100:
            optional = False                      # that much flour, bread or pasta is the dish, whatever the line says
        note = "; ".join(x for x in (lost, note_for(used, others, words, ing, len(ids) > 1)) if x)
        if ing["id"] == "dried-kidney-beans":
            note = "; ".join(x for x in (note, BOIL_HARD) if x)
        if note and norm(note) != norm(ing["name"]):      # "Long-grain rice (long-grain rice)"
            line["note"] = note
        if optional:
            line["optional"] = True
        g = grams_for(line.get("qty"), line.get("unit"), ing) or 0
        if ing["id"] in FAT and (g >= 250 and cooked_in_fat(ing["id"], src["steps"]) or (g >= 80 and FRYING.search(text))):
            line["absorb"] = 0.15                 # frying oil: only part of it ends up in the food
            line["note"] = frying_note(line.get("note"), src["steps"])
        lines.append(line)
        if TRACE is not None:
            TRACE.append({"src": src["source"], "id": src["srcId"], "name": src.get("name"), "part": l.get("part"), "text": text, "raw": raw, "parsed": [l["qty"], l["unit"]], "ids": ids, "line": dict(line), "grams": round(g, 1)})
        each = bool(re.search(r"\beach\b", low)) and line.get("unit") in ("tsp", "tbsp", "pinch", "g", "handful")
        for extra in ids[1:]:
            ex = {"id": extra}
            if each:
                ex["qty"], ex["unit"] = line["qty"], line["unit"]
            elif extra not in TO_TASTE and by[extra]["aisle"] != "spices-sauces" and by[extra]["storage"] != "spices" and not optional:
                missing.append(text)
            if optional:
                ex["optional"] = True
            lines.append(ex)
    if len(missing) > 1 or (missing and len(lines) < 6):
        return None, None, f"no amount given for {len(missing)} main ingredient(s): {missing[0][:60]}"
    if guessed > 2:
        return None, None, f"no amount given for {guessed} staple ingredients"
    return merge(lines), guessed, None


def merge(lines):
    """List a thing once where that loses nothing: "salt" in three places, sugar for the cake and for the icing."""
    out = []
    for n, line in enumerate(lines):
        others = [x for k, x in enumerate(lines) if k != n and x["id"] == line["id"] and (line.get("optional") or not x.get("optional"))]
        if "qty" not in line and "fry" not in line.get("note", "") and (any("qty" in x for x in others) or any(x in out for x in others)):
            continue
        same = next((m for m in out if "qty" in m and "qty" in line and m["unit"] in ("g", "ml", "tsp", "tbsp", "each", "clove")
                     and all(m.get(k) == line.get(k) for k in ("id", "unit", "optional", "absorb", "note"))), None)
        if same:
            total = same["qty"] + line["qty"]
            same["qty"] = int(total) if total == int(total) else round(total, 2)
        else:
            out.append(line)
    return out


# ------------------------------------------------------------------ the whole recipe

LIGHT = {"dinner": 120, "lunch": 100}      # a light main or a soup is fine when the portions look right
TARGET_KCAL = {"dinner": 560, "lunch": 480, "breakfast": 380, "snack": 220, "dessert": 340, "side": 200}
PREFIX = {"wikibooks": "wb", "pdr": "pd", "medlineplus": "ml", "howtocook": "hc", "own": "our"}
NOT_HEADLINE = TO_TASTE | STOCK_CUBES | {"eggs", "plain-flour", "vegetable-oil", "onion", "baking-powder", "bicarb", "yeast"}
CHAT = re.compile(r"\bhere\b|\b[Yy]ou can see\b|\boriginal (?:recipe|is)\b|\bI\b|\bI'(?:m|ve|ll)\b|\b(?i:my|me|we|our|click|cookbook|wikipedia|wikibooks|below|above)\b|\b(?i:this (?:page|article|module|wiki)|see (?:also|the))\b|https?:")


def describe(recipe, by):
    """A plain description for recipes whose source has none."""
    grams = {}
    for l in recipe["ingredients"]:
        if not l.get("optional"):
            grams[l["id"]] = grams.get(l["id"], 0) + (grams_for(l.get("qty"), l.get("unit"), by[l["id"]]) or 0)
    whole = sum(g for i, g in grams.items() if i != "water") or 1
    top = [i for i in sorted(grams, key=lambda i: -grams[i]) if i not in NOT_HEADLINE and by[i]["storage"] != "spices" and grams[i] >= .04 * whole][:3]
    names = [re.sub(r"\s*\([^)]*\)", "", by[i]["name"]) for i in top]
    names = [n if n[:2].isupper() or n.split()[0].lower() in PROPER else n[0].lower() + n[1:] for n in names]
    if len(names) < 2:
        return ""
    return "Made with " + (names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]) + "."


SWEET = set("sugar brown-sugar icing-sugar honey maple-syrup golden-syrup black-treacle palm-sugar condensed-milk dark-chocolate milk-chocolate white-chocolate cocoa jam dates raisins apple banana pears plums peaches "
            "strawberries raspberries blueberries berries cherries pineapple mango sweets caramel-sauce chocolate-sauce marshmallows ice-cream ready-custard instant-pudding pie-filling choc-nut-spread "
            "biscuits glace-cherries dried-apricots".split())
SUGARS = {"sugar", "brown-sugar", "icing-sugar", "honey", "maple-syrup", "golden-syrup", "black-treacle", "palm-sugar", "condensed-milk"}
SAVOURY = set("onion red-onion shallot spring-onion leek garlic black-pepper white-pepper ground-cumin curry-powder soy-sauce tamari mustard-powder dijon-mustard ketchup tomato chopped-tomatoes tomato-passata "
              "tomato-puree pasta-sauce parmesan pecorino cheddar feta mozzarella gruyere goats-cheese brie-camembert semi-hard-cheese gf-veg-stock gf-chicken-stock gf-beef-stock red-chilli green-chilli chilli-powder mild-chilli-powder "
              "chilli-flakes dried-chillies cider-vinegar white-wine-vinegar rice-vinegar fish-sauce olives capers".split())
SAVOURY_MEAL = [(r"egg.*(sandwich|muffin)", ["breakfast", "lunch"]), (r"sandwich|pizza|toast|burger|wrap|\bpies?\b|tart|galette|pasty|pastr|quiche|jambon", ["lunch", "dinner"]),
                (r"puffs?|fritter|chips|\bdips?\b|cheese cakes|scone", ["snack", "side"])]


def right_meal(recipe, by):
    """The meal was guessed from the name. The ingredients can show it's wrong: "Venison Pie" isn't a dessert, nor is rasmalai a dinner."""
    main = [l for l in recipe["ingredients"] if not l.get("optional")]
    ids, first = {l["id"] for l in main}, recipe["mealTypes"][0]
    meaty = any({"meat", "fish", "shellfish"} & set(by[i]["flags"]) for i in ids - {"lard", "suet", "pork-fat"})
    if first == "dessert" and (meaty or (ids & SAVOURY and not ids & SWEET)):
        return next((mt for rx, mt in SAVOURY_MEAL if re.search(rx, recipe["name"], re.I)), ["dinner", "lunch"])
    if first in ("dinner", "lunch", "side") and not meaty and not ids & SAVOURY:
        g = {l["id"]: grams_for(l.get("qty"), l.get("unit"), by[l["id"]]) or 0 for l in main if l["id"] != "water"}
        if sum(g[i] for i in SUGARS & g.keys()) >= .12 * (sum(g.values()) or 1):
            if first != "side":
                return ["dessert"]
            if re.search(r"(?<!corn)bread|cake|loaf|muffin|\bbuns?\b", recipe["name"], re.I):
                return ["snack", "dessert"]
        elif first != "side" and len(ids - SEASONING) <= 4 and not re.search(r"soup|stew|curry|salad|pie|sandwich", recipe["name"], re.I) and \
                all(by[i]["aisle"] in ("fruit-veg", "spices-sauces") or i in SEASONING or i in ("butter", "milk", "double-cream", "buttermilk", "sugar", "plain-flour", "cornflour") for i in ids):
            return ["side"]                               # a plate of vegetables
    return recipe["mealTypes"]


# Fine without an amount: seasoning, herbs and oil ...
SEASONING = set("water salt honey lemon lime lemon-juice lime-juice coriander parsley mint basil dill chives spring-onion thyme rosemary sage tarragon chervil bay-leaf red-chilli green-chilli scotch-bonnet garlic ginger "
                "vanilla flavour-extract cinnamon food-colour soy-sauce tamari sesame-seeds lemon-zest celery-leaves curry-leaves pandan kaffir-lime-leaves banana-leaves capers olives pickled-jalapenos sriracha "
                "maple-syrup golden-syrup black-treacle nori kombu wakame corn-husks edible-flowers smoking-wood lemongrass epazote fresh-oregano marjoram garlic-chives fenugreek-leaves vine-leaves sausage-casings watercress rocket pickled-onions "
                "gherkins poppadoms prawn-crackers tortilla-chips crispy-onions rice-paper bouquet-garni".split()) | FAT
# ... and things that finish a dish or grease a tin.
FINISH = set("butter margarine parmesan pecorino cheddar little-gem lettuce-mixed icing-sugar jam apple-sauce almonds pistachios walnuts pecans hazelnuts mixed-nuts mixed-seeds coconut glace-cherries "
             "strawberries raspberries blueberries cherries chocolate-sauce caramel-sauce sweets ice-cream soured-cream natural-yogurt cocoa cornflour cooked-rice".split())


def too_vague(recipe, by):
    """Food the recipe can't be made without, listed with no amount: the reason to leave it out, or None."""
    main = [l for l in recipe["ingredients"] if not l.get("optional")]
    known = {l["id"] for l in main if l.get("qty") is not None}
    vague = [l["id"] for l in main if l.get("qty") is None and l["id"] not in SEASONING | known and by[l["id"]]["aisle"] != "spices-sauces" and by[l["id"]]["storage"] != "spices"]
    bulk = [i for i in vague if i not in FINISH]
    if len(vague) > 2 or len(bulk) > 1 or any(by[i]["aisle"] == "meat-fish" for i in vague) or \
            (bulk and (len(vague) > 1 or len(main) < 7 or recipe["mealTypes"][0] not in ("dinner", "lunch"))) or (len(vague) > 1 and len(main) < 6):
        return f"no amount given for {len(vague)} ingredient(s): {', '.join(by[i]['name'].lower() for i in vague[:4])}"
    return None


def tidy_description(s):
    """Keep the plain sentences about the dish; drop chat and talk about the page."""
    keep = []
    for sent in re.split(r"(?<=[.!?])\s+(?=[A-Z])", re.sub(r"\s+", " ", s or "").strip()):
        if CHAT.search(sent) or len(sent) < 12 or not re.search(r"[.!?]$", sent):
            continue
        if sum(map(len, keep)) + len(sent) > 260:
            break
        keep.append(sent)
    return british(" ".join(keep))


NOT_MEAT = {"soup-bones", "fish-bones", "prawn-shells", "squid-ink", "sausage-casings", "pork-fat"}
BONY = {"whole-chicken", "chicken-legs", "pork-ribs", "turkey", "duck", "mussels", "clams", "lobster", "crab", "ham-hock", "rabbit", "game-bird", "chicken-wings"}
STARCHY = {"potato", "sweet-potato", "cassava", "plantain", "taro", "cooked-rice", "corn-tortillas", "tortilla-wraps", "gnocchi", "pizza-dough"}
DIP = re.compile(r"\b(?:dip|spread|butter|tapenade|guacamole|moutabbal|hummus|houmous|p[aâ]t[eé]|salsa|sauce|chutney|relish|pickles?|jam|marmalade|dressing|duxelles|paste)\s*(?:\(.*)?$", re.I)


def contents(recipe, by):
    """What the pan holds, in grams: food (dried food as cooked), boneless meat or fish, liquid (and how much of it is stock), dry or starchy food, and the number of eggs."""
    has = dict.fromkeys(("food", "meat", "wet", "stock", "starch", "eggs"), 0)
    for l in recipe["ingredients"]:
        ing = by[l["id"]]
        g = grams_for(l.get("qty"), l.get("unit"), ing) or 0
        if l["id"] in STOCK_CUBES:
            ml = re.search(r"(?:made up to|and use) (\d+) ml", l.get("note", ""))
            has["wet"] += int(ml.group(1)) if ml else 0
            has["stock"] += int(ml.group(1)) if ml else 0
        elif l["id"] == "water":
            has["wet"] += g
        if l.get("optional") or l["id"] in STOCK_CUBES or ing["aisle"] == "drinks" or l["id"] == "water" or "absorb" in l:
            continue
        dry = ing["aisle"] == "tins-dry" and 300 < ing["per100g"]["kcal"] < 400 and "each" not in (ing.get("units") or {})
        has["food"] += g * (2.3 if dry else 1)
        if dry or ing["aisle"] == "bakery" or l["id"] in STARCHY:
            has["starch"] += g
        if {"meat", "fish", "shellfish"} & set(ing["flags"]) and ing["aisle"] == "meat-fish" and l["id"] not in NOT_MEAT:
            has["meat"] += g * (.55 if l["id"] in BONY else 1)
        if l["id"] == "eggs":
            has["eggs"] += g / 55
    return has


def guess_portions(recipe, total, by, soup=False):
    """Portions for a recipe that doesn't say: enough calories for the meal, but not more than about
    550 g of cooked food (450 ml of soup, 220 g of a side dish), 190 g of raw meat or fish, or 2-3 eggs each."""
    meal, has = recipe["mealTypes"][0], contents(recipe, by)
    if DIP.search(recipe["name"]) and meal in ("side", "snack", "dinner", "lunch"):
        return max(1, min(12, round(max(total / 200, has["food"] / 100))))
    target = 240 if meal == "lunch" and "side" in recipe["mealTypes"] else TARGET_KCAL[meal]
    if meal in ("dinner", "lunch") and has["starch"] < 100:
        target = min(target, 420)                 # rice, bread or potatoes come on the side
    n = max(total / target, has["food"] / (220 if meal == "side" else 550), has["meat"] / 190)
    if soup:
        n = max(n, (has["food"] + has["wet"]) / 450)
    n = max(n, has["stock"] / 700)                # a stew with four litres of stock isn't for three
    if meal in ("dinner", "lunch", "breakfast") and has["starch"] < 150:
        n = max(n, has["eggs"] / 2.5)
    if n < 1.5 and (total >= 480 or has["food"] >= 400) and meal in ("dinner", "lunch", "side"):
        n = 2                                     # few recipes are written for one
    return max(1, min(12, round(n)))


def settle_servings(recipe, src, by):
    """Check the portions make sense, changing the meal or the number of portions if
    needed. Returns a reason to leave the recipe out, or None."""
    total = recipe_kcal_per_portion({**recipe, "servings": 1}, by)
    if total is None:
        return "an ingredient amount has no weight"
    meals, stated, cat = recipe["mealTypes"], src["servings"], src["category"]
    if not stated:
        recipe["servings"] = guess_portions(recipe, total, by, cat == "soup")
        recipe["servingsEstimated"] = True
    elif contents(recipe, by)["meat"] / stated > 330:      # "serves 4" for a 2.5 kg joint
        recipe["servings"] = stated = round(contents(recipe, by)["meat"] / 220)
        recipe["servingsEstimated"] = True
    k = total / recipe["servings"]
    if stated or k < KCAL_RANGE[meals[0]][0]:
        fits = [m for m in meals if LIGHT.get(m, KCAL_RANGE[m][0]) <= k <= KCAL_RANGE[m][1]]
        if fits:
            recipe["mealTypes"] = [fits[0]] + [m for m in meals if m != fits[0]]
            return None
        low = KCAL_RANGE[meals[0]][0]
        if k < low and (stated or 0) >= 12 and meals[0] in ("dessert", "snack", "breakfast") and k >= 20:   # "36 biscuits"
            each = -(-120 // k)
            recipe["servings"] = max(1, round(stated / each))
            recipe["makes"] = f"Makes about {stated}, so {each:g} each."
            return None if fit_servings(recipe, by) else "implausible portions"
        light = "snack" if meals[0] in ("dessert", "breakfast", "snack") else "side"
        weight = sum(grams_for(l.get("qty"), l.get("unit"), by[l["id"]]) or 0 for l in recipe["ingredients"] if not l.get("optional")) / recipe["servings"]
        if k < low and (k >= KCAL_RANGE[light][0] or (k >= 10 and weight >= 40)):                   # a light dish: a side or snack, not a meal
            recipe["mealTypes"] = [light]
            return None
    before = recipe["servings"]
    if not fit_servings(recipe, by):
        return f"implausible calories ({recipe_kcal_per_portion(recipe, by):.0f} kcal per portion even after adjusting servings)"
    now = recipe["servings"]
    if now != before:
        if max(now, before) > 2 * min(now, before):
            return f"the stated {before} servings don't fit the amounts"
        recipe["servingsEstimated"] = True
    return None


IN_BRINE = {"salt", "sugar", "brown-sugar", "honey", "golden-syrup", "black-treacle", "maple-syrup", "cider-vinegar", "vinegar", "white-wine-vinegar", "apple-juice", "white-wine", "beer"}


def brined(lines, by):
    """Meat that sits in a brine is lifted out of it: the cup of honey in the brine isn't eaten."""
    g = [grams_for(l.get("qty"), l.get("unit"), by[l["id"]]) or 0 for l in lines]
    if sum(x for l, x in zip(lines, g) if l["id"] == "salt") < 150 or not any(by[l["id"]]["aisle"] == "meat-fish" and x >= 400 for l, x in zip(lines, g)):
        return
    for l, x in zip(lines, g):
        if l["id"] in IN_BRINE and x >= 40:
            l["absorb"] = .1
            l["note"] = "; ".join(n for n in (l.get("note"), "for the brine (only a little is absorbed)") if n)


def convert_text(src, matcher, by, cuisine_for):
    """(recipe, None) or (None, reason)."""
    steps = tidy_steps(src["steps"])
    if sum(map(len, steps)) < (160 if len(steps) < 2 else 90):
        return None, "the method is too short to follow"
    lines, guessed, reason = build_lines(src, matcher, by)
    if reason:
        return None, reason
    dried_beans(lines, steps)
    brined(lines, by)
    main = [l for l in lines if not l.get("optional")]
    if len({l["id"] for l in main} - {"water", "salt", "black-pepper"}) < 2 and not (guessed and len(main) > 1):
        return None, "fewer than two main ingredients"
    ids = [l["id"] for l in lines]
    tools, cat = infer_tools(src["toolText"]), src["category"]
    if tools == ["hob"] and not src["cookMins"] and not re.search(r"\b(boil|simmer|fry|heat|pan|saut|cook|melt|toast)", src["toolText"], re.I):
        tools = []                                # nothing is cooked
    recipe = {
        "id": f"{PREFIX[src['source']]}-{slugify(src['srcId'])}",
        "name": re.sub(r"\s+", " ", src["name"]).strip(),
        "description": tidy_description(src["description"]),
        "cuisine": cuisine_for(src["cuisineRaw"]),
        "origin": src["origin"],
        "mealTypes": list(src["mealTypes"]),
        "servings": int(src["servings"] or (4 if guessed else 1)),
        "prepMins": int(src["prepMins"]), "cookMins": int(src["cookMins"]),
        "difficulty": src["difficulty"],
        "spice": src["spice"] or 0,
        "cost": guess_cost(ids, by),
        "tools": tools,
        "onePot": False,
        "batchCook": cat == "soup" or "slow-cooker" in tools,
        "freezerFriendly": cat == "soup",
        "goodForLeftovers": cat == "soup",
        "lunchbox": cat == "salad",
        "season": "all year",
        "tags": [t for t in dict.fromkeys(src["tags"]) if t and t.lower() != (src["origin"] or "").lower()][:5],
        "ingredients": lines,
        "steps": steps,
        "source": {k: src["source_info"][k] for k in ("name", "url", "licence", "author")},
    }
    if src.get("waitMins"):
        recipe["waitMins"] = int(src["waitMins"])
    if src.get("timesEstimated"):
        recipe["timesEstimated"] = True
    if guessed:
        recipe["amountsEstimated"] = True
        src = dict(src, servings=src["servings"] or 4)
    recipe["mealTypes"] = right_meal(recipe, by)
    reason = too_vague(recipe, by) or settle_servings(recipe, src, by)
    if reason:
        return None, reason
    now, water = recipe["servings"], sum(grams_for(l.get("qty"), l.get("unit"), by[l["id"]]) or 0 for l in lines if l["id"] == "water")
    brine = water >= 900 or re.search(r"\b(brine|cure|curing|salt crust|bury|bed of salt|soak)\w*\b", " ".join(steps), re.I)
    for l in main:
        g = grams_for(l.get("qty"), l.get("unit"), by[l["id"]]) or 0
        if g / now > MOST.get(l["id"], 1e9) and not (brine and l["id"] in ("salt", "sugar", "brown-sugar", "bicarb")):
            return None, f"implausible amount: {g:.0f} g of {by[l['id']]['name'].lower()} for {now}"
    mild_chilli(recipe)
    if src["spice"] is None:
        recipe["spice"] = spice_level(main, now, by)
    recipe["description"] = " ".join(x for x in (recipe["description"] or describe(recipe, by), recipe.pop("makes", "")) if x)
    return recipe, None


# ------------------------------------------------------------------ tests

def _tests():
    from recipe_text import parse_line
    from strict_match import load_strict
    ings, m, problems, _ = load_strict()
    by = {i["id"]: i for i in ings}
    fails = len(problems)
    names = set(WEIGHTS) | LIQUID | set(BOTTLE) | WHOLE | set(COOKED) | set(DRIED) | set(DRIED.values()) | FISH | set(MOST) | TO_TASTE | FAT | {i for ids, _, _ in PIECE + PACKS for i in ids}
    unknown = sorted(n for n in names if n not in by)
    if unknown:
        fails += 1
        print("ids that don't exist:", unknown)

    def one(text, part=""):
        lines, _, why = build_lines({"lines": [dict(parse_line(text), part=part), dict(parse_line("1 tsp nutmeg"), part="")]}, m, by)
        if why:
            return why
        x = next((l for l in lines if l["id"] != "nutmeg"), None)
        return x and (x["id"], x.get("qty"), x.get("unit"), x.get("note", ""))

    for text, want in [
        ("2 cups all-purpose flour", ("plain-flour", 250, "g", "")), ("1 cup (240 ml) white sugar", ("sugar", 200, "g", "")),
        ("1 cup milk", ("milk", 240, "ml", "")), ("2 cups chicken broth", ("gf-chicken-stock", 1, "each", "made up to 500 ml with boiling water")),
        ("1 whole chicken, cut up", ("whole-chicken", 1, "each", "cut up")), ("6 chicken thighs", ("chicken-thighs", 6, "each", "")),
        ("1 whole chicken, cut up (or any 8 chicken pieces, such as leg and wing)", ("whole-chicken", 1, "each", "cut up; or any 8 chicken pieces, such as leg and wing")),
        ("8 bone-in, skin-on chicken thighs", ("chicken-legs", 8, "each", "bone-in and skin-on")), ("2 kg (4 lbs) chicken pieces", ("chicken-legs", 2000, "g", "")),
        ("3 chicken breast halves, cut into strips", ("chicken-breast", 3, "each", "cut into strips")), ("4 lb chicken", ("whole-chicken", 1800, "g", "")), ("500 g chicken", ("chicken-thighs", 500, "g", "")),
        ("2 (3 1/2) pound whole chickens", ("whole-chicken", 3200, "g", "")), ("4 (6-ounce) (170 g) center-cut salmon fillets", ("salmon", 680, "g", "centre-cut salmon fillets")), ("1 cup dried beans (black-eyed peas or kidney beans)", ("dried-black-eyed-peas", 170, "g", "black-eyed peas or kidney beans")),
        ("1 can diced tomatoes", ("chopped-tomatoes", 1, "tin", "")), ("2 garlic cloves, minced", ("garlic", 2, "clove", "minced")),
        ("1 cup dried chickpeas, soaked overnight", ("dried-chickpeas", 200, "g", "soaked overnight")), ("1 can chickpeas", ("chickpeas", 1, "tin", "")),
        ("2 tbsp soy sauce or tamari", ("tamari", 2, "tbsp", "")), ("1 stick butter", ("butter", 115, "g", "")),
        ("1 packet yeast", ("yeast", 7, "g", "1 packet")), ("3 tbsp chopped fresh parsley", ("parsley", 3, "tbsp", "chopped")),
        ("1 lb ground beef", ("beef-mince", 450, "g", "")), ("2 inch piece of ginger", ("ginger", 25, "g", "a 5 cm piece")),
        ("1 cinnamon stick", ("cinnamon-stick", 1, "each", "")), ("4 slices cheddar cheese", ("cheddar", 4, "slice", "")),
        ("28 oz canned tomatoes", ("chopped-tomatoes", 790, "g", "")), ("2 cups cooked lentils", ("tinned-lentils", 390, "g", "")),
        ("1 cup chopped onion", ("onion", 1, "each", "chopped")), ("4 cod fillets", ("white-fish", 560, "g", "about 4; cod fillets")),
        ("2 cups cooked macaroni", ("dried-pasta", 90, "g", "weight before cooking; macaroni")), ("3 serrano chilies", ("green-chilli", 3, "each", "serrano chillies")),
        ("1 fresh coconut, grated", ("fresh-coconut", 1, "each", "grated")), ("2 tbsp corn flour", ("cornflour", 2, "tbsp", "")), ("1 cup corn flour", ("polenta", 155, "g", "corn flour")),
        ("125 g corn flour (cornstarch)", ("cornflour", 125, "g", "")), ("5 cups instant corn flour (masa harina)", ("masa-harina", 580, "g", "instant corn flour")),
        ("1/2 tsp soda", ("bicarb", .5, "tsp", "")), ("25 g fresh yeast", ("yeast", 8, "g", "or 25 g fresh yeast")), ("1 bunch spinach", ("spinach", 250, "g", "1 bunch")),
        ("5 sprigs parsley", ("parsley", 5, "sprig", "")), ("2 bay leaves", ("bay-leaf", 2, "each", "")),
        ("1 cup warm water", ("water", 240, "ml", "warm")), ("1/8 tsp cayenne pepper", ("chilli-powder", .125, "tsp", "cayenne pepper")), ("5 cloves", ("cloves", 5, "each", "")),
        ("2 cups kidney beans, soaked overnight", ("dried-kidney-beans", 370, "g", "soaked overnight; boil hard for 10 minutes before simmering")),
        ("1/4 cup paprika", ("paprika", 4, "tbsp", "")), ("2 cups mashed banana", ("banana", 4, "each", "mashed")), ("1 lb cherry tomatoes, halved", ("cherry-tomatoes", 450, "g", "halved")),
        ("3 cooking spoons palm oil", ("palm-oil", 135, "ml", "")), ("1 bottle red wine", ("red-wine", 750, "ml", "")),
        ("50 g butter, for the pastry", ("butter", 50, "g", "for the pastry")), ("1 cup (240 g) rolled oats", ("porridge-oats", 90, "g", "")),
        ("1 can lentils", ("tinned-lentils", 1, "tin", "")), ("1 cup basmati rice, cooked", ("cooked-rice", 165, "g", "basmati rice")),
        ("2 tbsp butter, coconut oil, or lard, melted", ("butter", 2, "tbsp", "or coconut oil or lard; melted")), ("100 g butter or margarine", ("butter", 100, "g", "or margarine")),
        ("3 chicken eggs", ("eggs", 3, "each", "")), ("3 tbsp chocolate chips, pine nuts, or raisins", ("dark-chocolate", 3, "tbsp", "chocolate chips; or raisins")),
        ("A few caraway seeds", ("caraway-seeds", 1, "pinch", "3 seeds")), ("6 potatoes, plus 2 more for later", ("potato", 6, "each", "2 more for later")),
    ]:
        got = one(text)
        if got != want:
            fails += 1
            print(f"FAIL {text!r}: got {got}, want {want}")
    for text in ("2 cloves red onion", "1 cup unicorn dust", "1 packet seaweed thing", "1 can butter", "200 g beef with breadcrumbs", "100 g chocolate with hazelnuts", "2 cups rice noodle and wheat mix"):
        got = one(text)
        if not isinstance(got, str):
            fails += 1
            print(f"FAIL {text!r} should be rejected, got {got}")
    for text, bad in [("2 tbsp tamari (or use soy sauce)", "soy"), ("1 tbsp sunflower oil or peanut oil", "peanut"), ("2 corn tortillas (or flour tortillas)", "flour")]:
        got = one(text)
        if not isinstance(got, tuple) or bad in got[3]:
            fails += 1
            print(f"FAIL {text!r}: the unsafe alternative should be dropped, got {got}")
    for text, part, optional in [("2 cups flour, plus extra for dusting", "", False), ("250 g flour (plus more for rolling / dusting)", "", False), ("Flour, for dusting", "", True), ("60 g pesto, plus more to serve", "", False),
                                 ("100 g walnuts", "Topping", False), ("100 g flour", "Crumble topping", False), ("50 g walnuts (optional)", "", True), ("100 g flour", "Toppings", False),
                                 ("6 tbsp parmesan, plus extra for serving if desired", "", False), ("10 g parsley, some reserved for garnish", "", False), ("4 burger buns, to serve", "", False), ("Burger buns, to serve", "", True),
                                 ("30 g soured cream", "Suggested toppings", True), ("Soured cream", "Toppings", True), ("250 g mozzarella", "Toppings", False), ("50 g walnuts", "Toppings (optional)", True), ("3 cups flour (more if you like)", "", False), ("4 tomatoes, optionally skinned", "", False), ("200 ml cream (use half milk, if desired)", "", False),
                                 ("100 g cheddar (plus Gruyere optional)", "", False), ("Optional: 1 tsp chilli flakes", "", True), ("1 cup raisins (optional: soaked in rum)", "", True),
                                 ("3 cups all-purpose flour (optional: try using some sorghum flour)", "", False), ("1 cup walnut pieces (toasted if desired)", "", False), ("1 loaf white bread", "Serving", False),
                                 ("Pita bread", "Serving", True), ("300 g pasta (optional)", "", False)]:
        lines, _, why = build_lines({"lines": [dict(parse_line(text), part=part)]}, m, by)
        if why or bool(lines[0].get("optional")) != optional:
            fails += 1
            print(f"FAIL {text!r} [{part}] should {'' if optional else 'not '}be optional: {why or lines}")
    kept = merge([{"id": "plain-flour"}, {"id": "plain-flour", "qty": 1, "unit": "tbsp", "optional": True}, {"id": "salt"}, {"id": "salt"}])
    if [l["id"] for l in kept] != ["plain-flour", "plain-flour", "salt"]:
        fails += 1
        print("FAIL merge: a required ingredient must never be dropped in favour of an optional one", kept)
    print("convert_text tests:", "all passed" if not fails else f"{fails} failed")
    return not fails


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(0 if _tests() else 1)
