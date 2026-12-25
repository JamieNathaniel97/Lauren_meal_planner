"""Make a recipe's WORDS match its safe ingredients.

Used by tools/import_all.py on every imported recipe and converted version.
For a recipe that is gluten-free (or nut-free) by its main ingredients:

1. Optional extras that aren't safe ("Naan; to serve", "flour, for dusting")
   are swapped for the safe version, or dropped if there isn't one.
2. Gluten words in the name/description/notes/steps are rewritten to the safe
   version: soy sauce -> tamari, "lightly floured surface" -> "surface dusted
   with gluten-free flour", "serve with crusty bread" -> "serve with
   gluten-free bread", and so on. Nut words in nut-free recipes likewise.
3. Hand-reviewed fixes from tools/recipe_fixes.json are applied last.

tools/safety_scan.py then checks that nothing unsafe is left.
"""

import json
import re
from pathlib import Path

import safety_scan as scan
from import_common import FLOUR_VERB, NOT_PASTA, dust_with, swap_note

TOOLS = Path(__file__).resolve().parent
FIXES = json.loads((TOOLS / "recipe_fixes.json").read_text(encoding="utf-8"))

GF_FLOURS = ["gf-flour", "rice-flour", "glutinous-rice-flour", "gram-flour", "buckwheat-flour", "potato-starch", "tapioca-starch", "masa-harina", "polenta", "masarepa",
             "teff-flour", "coconut-flour", "cassava-flour", "sorghum-flour", "millet-flour", "quinoa-flour", "oat-flour-gf", "chestnut-flour", "ground-almonds"]
CALLED = {"polenta": "cornmeal", "oat-flour-gf": "gluten-free oat flour"}       # what a method calls it, when that isn't just its name

# Optional extras: unsafe id -> safe id (None = drop the line).
OPTIONAL_GF = {"self-raising-flour": "gf-self-raising", "wholemeal-flour": "gf-flour", "crackers": "gf-crackers", "pretzels": "gf-pretzels",
               "worcestershire-sauce": "tamari", "brown-sauce": "ketchup", "asafoetida": "gf-asafoetida", "semolina": "polenta", "teriyaki-sauce": "gf-teriyaki", "tortilla-chips": "tortilla-chips",
               "hoisin": "gf-hoisin", "oyster-sauce": "gf-oyster-sauce", "beer": "gf-beer", "sponge-cake": "gf-sponge", "sponge-fingers": "gf-sponge-fingers", "stuffing": "gf-stuffing",
               "crispy-onions": None, "soup-mix": None, "yeast-extract": None, "malted-cereal": None, "granola": None, "wheat-germ": None, "rye-flour": "gf-flour",
               "plain-flour": "gf-flour", "strong-flour": "gf-flour", "bread": "gf-bread", "baguette": "gf-bread", "cornbread": "gf-bread",
               "brioche": "gf-bread", "rye-bread": "gf-bread", "flatbread": "gf-flatbread", "biscuits": "gf-biscuits",
               "soy-sauce": "tamari", "dark-soy": "tamari", "egg-noodles": "rice-noodles", "spaghetti": "gf-spaghetti",
               "dried-pasta": "gf-pasta", "porridge-oats": "gf-oats", "breadcrumbs": "gf-breadcrumbs",
               "cornflakes": None, "couscous": "quinoa", "bulgur": "quinoa", "tortilla-wraps": "corn-tortillas"}
OPTIONAL_NF = {"walnuts": "pumpkin-seeds", "pecans": "pumpkin-seeds", "pistachios": "pumpkin-seeds",
               "almonds": "sunflower-seeds", "hazelnuts": "sunflower-seeds", "cashews": "sunflower-seeds",
               "peanuts": "sunflower-seeds", "pine-nuts": "sunflower-seeds", "peanut-butter": "sunflower-butter",
               "peanut-oil": "vegetable-oil", "mixed-nuts": "pumpkin-seeds", "nut-oil": "olive-oil", "ground-almonds": None, "chestnuts": None, "pesto": None,
               "choc-nut-spread": None, "marzipan": None, "almond-extract": "vanilla"}


def _gluten(ing):
    return "gluten" in ing["flags"] or "gluten" in ing["allergens"]


def _nuts(ing):
    return bool({"nuts", "peanuts", "lupin"} & set(ing["allergens"])) or "pine-nut" in ing["flags"]


def _cap(src, rep):
    return rep[:1].upper() + rep[1:] if src[:1].isupper() else rep


# ------------------------------------------------------------------ word rewriting

def _protect(text, recipe_id):
    """Hide allowed phrases (figures of speech, stated swaps) from the rewrites."""
    kept = []

    def hide(m):
        kept.append(m.group(0))
        return f"\x00{len(kept) - 1}\x00"
    for p in scan.ALLOW_PHRASES + scan.ALLOW_RECIPE.get(recipe_id, []):
        text = re.sub(p, hide, text, flags=re.I)
    return text, kept


def _restore(text, kept):
    while "\x00" in text:
        text = re.sub(r"\x00(\d+)\x00", lambda m: kept[int(m.group(1))], text)
    return text


def _qualified(text, m):
    return scan.qualified(text, m.start(), m.group(0))


# Kinds of bread and biscuit that keep their name: "gluten-free banana bread", "gluten-free oat biscuits".
KIND = ("banana |corn |potato |pumpkin |courgette |zucchini |soda |fruit |nut |walnut |olive |garlic |cheese |ginger |tea |sweet |spiced |quick |steamed |fry |fried |coconut |rice |oat |cornmeal |"
        "millet |raisin |monkey |spoon |date |apple |lemon |almond |chocolate chip |chocolate |peanut butter |sunflower seed butter |sugar |butter |cinnamon |star |meringue |bran |blueberry |hazelnut ")


def gluten_rules(ids, ing_by_id, omelette=False, main=None):
    """(regex, replacement-function) pairs for a gluten-free recipe. `main`: the ingredients that aren't optional."""
    has = lambda *xs: any(x in ids for x in xs)
    flours = [f for f in GF_FLOURS if f in (ids if main is None else main)] or [f for f in ("cornflour",) if f in (ids if main is None else main)]
    if has("gf-flour", "gf-self-raising") or len(flours) != 1:
        flour_name = "gluten-free flour"
    else:                                         # "stir in the flour" in a recipe whose only flour is maize
        name = re.sub(r"\s*\([^)]*\)", "", ing_by_id[flours[0]]["name"].lower())
        flour_name = CALLED.get(flours[0]) or name.split(",")[0].strip()      # "cassava flour, garri or yam flour"
    grain = "quinoa" if has("quinoa") else "brown rice" if has("brown-rice") else "rice"

    def plain(rep):
        return lambda m, t: _cap(m.group(0), rep)

    def brand(rep):
        """A brand's capital letter isn't kept, except where a sentence starts."""
        return lambda m, t: rep[0].upper() + rep[1:] if re.search(r"(^|[.!?:])\s*$", t[:m.start()]) else rep

    def unless_covered(word_key, rep):
        def f(m, t):
            if scan.COVERED_BY.get(word_key, set()) & ids or _qualified(t, m):
                return m.group(0)
            return _cap(m.group(0), rep(m) if callable(rep) else rep)
        return f

    def flour(m, t):
        if _qualified(t, m):
            return m.group(0)
        return _cap(m.group(0), flour_name + ("s" if m.group(0).lower().endswith("s") else ""))

    def prefix(m, t):
        """gluten-free X, unless the ingredients already make it so (or it's only a cone shape)."""
        if m.group(0).lower() in ("cone", "cones") and not scan.food_cone(t):
            return m.group(0)
        if _qualified(t, m) or scan.COVERED_BY.get(scan._singular(m.group(0)), set()) & ids:
            return m.group(0)
        if re.match(r"(?:English|Portuguese|French|Italian|Cuban|Kaiser|Danish|Scotch|Yorkshire)\b", m.group(0)):      # the capital belongs to the name
            return ("Gluten-free " if re.search(r"(?:^|[.!?:]\s*)$", t[:m.start()]) else "gluten-free ") + m.group(0)
        return _cap(m.group(0), "gluten-free " + (m.group(0) if m.group(0)[1:2].isupper() else m.group(0)[0].lower() + m.group(0)[1:]))

    return [
        (r"\b(?:flour(?:ed)?|wheat|white|whole[- ]?wheat|wholemeal) tortillas?(?: wraps?)?\b|(?<!corn )\btortilla wraps?\b",
         lambda m, t: m.group(0) if omelette or _qualified(t, m) else _cap(m.group(0), "corn tortilla" + ("s" if m.group(0).lower().endswith("s") else ""))),
        (r"\boat flour\b", lambda m, t: m.group(0) if _qualified(t, m) else _cap(m.group(0), "gluten-free oat flour")),
        (r"\s*,? or (?:condensed )?cream of \w+ soup\b", lambda m, t: ""),
        (r"\bgraham crumbs\b|\bgraham(?! cracker)\b", plain("gluten-free biscuit crumbs")),
        (r"\b(on|with|over|of) ((?:the |some |your |slices of |a slice of |hot |warm |buttered |dry |crisp |crunchy |fresh |thin |freshly |garlic |french )*)toast\b(?!ed|ing)",
         lambda m, t: f"{m.group(1)} {m.group(2)}gluten-free toast"),
        (r"\bmaida ?/ ?(?=rice flour)|(?<=rice flour) ?/ ?maida\b", lambda m, t: ""), (r"\bmaida(?: flour)?\b", flour), (r"\bsoya? ?beans? sauce\b", plain("tamari")),
        (r"\b(?:maggi|knorr|oxo|royco)(?: brand)? (?:(?:stock|seasoning|bouillon|chicken|beef|vegetable) )?(cubes?)\b", lambda m, t: _cap(m.group(0)[1:], f"gluten-free stock {m.group(1)}")),
        (r"(, | and | or | plus | some )toast\b(?= (?:by|on the side|alongside|and|or)\b|[,.;]|$)", lambda m, t: f"{m.group(1)}gluten-free toast" if re.search(r"\b(?:serve[ds]?|serving|eat|enjoy)\b[^.]*$", t[:m.start()], re.I) else m.group(0)),
        (r"\b(?:dried |fresh )?lo mein(?: noodles?)?\b", plain("rice noodles")), (r"\bin (sandwiches|wraps)\b", lambda m, t: f"in gluten-free {m.group(1)}"),
        (r"\b((?:portuguese|garlic|kaiser|french|italian|cuban|split|hoagie|submarine|steak) )+rolls?\b", prefix),
        (r"\b(spaghetti|lasagn[ae]|macaroni|linguine|fettuccine|penne|rotini|bow tie|elbow) noodles?\b", lambda m, t: m.group(1) if {"gf-pasta", "gf-spaghetti", "gf-lasagne"} & ids else m.group(0)),
        (rf"\b(?:(?:{KIND})+(?:muffins?|scones?)|(?:crisped |crispy |puffed |toasted )?(?:rice |corn |bran |wheat )cereals?)\b", prefix),
        (r"\b(?:ice[- ]cream |waffle |wafer |sugar )?(?:cones\b|(?<=[a-z] )cone\b)|\bwafers?\b(?! cones?)|\b(?:mat[sz]oh?|mat[sz]ah?|croissants?|muffins?|scones?|pretzels?|cereals?|corn ?flakes?|rusks?|"
         r"crispbreads?|saltines?|melba toast|crostini|bruschettas?|bagels?|crumpets?|english muffins?|grissini|bread ?sticks?|pizzas?|(?:cake|pancake|brownie|muffin|biscuit|cornbread|waffle|stuffing|soup|gravy|batter|baking) mix(?:es)?|(?:bread|sage and onion|packet) stuffing|"
         r"(?:pie|tart|flan) (?:crusts?|shells?|cases?|dough)|wontons?|(?:egg|spring) roll wrappers?|ciabatta|focaccia|challah|oats|oatmeal|oat ?cakes?|gravy (?:granules|powder|browning)|tempura|"
         r"ravioli|tortellini|cannelloni|fusilli|rigatoni|farfalle|angel hair|ditalini|(?:sponge|pound|angel food) cake|toast points?|garlic toast|teriyaki sauce|teriyaki|"
         r"cream of \w+(?: \w+)? soup|(?:dinner|crusty) rolls?)\b", prefix),
        (r"\b(?:granola|muesli)\b", lambda m, t: m.group(0) if _qualified(t, m) or "gf-oats" in ids else _cap(m.group(0), "gluten-free " + m.group(0).lower())),
        (r"(?<!rice[- ])\bvermicelli\b", lambda m, t: m.group(0) if {"rice-noodles", "glass-noodles"} & ids or _qualified(t, m) else _cap(m.group(0), "rice vermicelli")),
        (r"\bsoy\b(?![ -]?(?:sauces?|milk|beans?|mince|flour|protein|chunks?|curls?|lecithin|yogh?urt|cream|oil|wax|crumbles|free|based)\b)", plain("tamari")),
        (r"\bboth soy sauces\b", plain("the tamari")),
        (r"\bsweet soy sauce\b", unless_covered("-", "gluten-free sweet soy sauce")),
        (r"\b(light |dark |regular |thin |thick |chinese |japanese )?soya? sauces?\b", unless_covered("-", "tamari")),
        (FLOUR_VERB, lambda m, t: dust_with(m, t, flour_name)),
        (r"\bflouring ((?:your|the|both) \w+)\b", lambda m, t: _cap(m.group(0), f"dusting {m.group(1)} with gluten-free flour")), (r"\bflouring\b", plain("dusting with gluten-free flour")),
        (r"\bnoodle (?=layers?\b|dough\b|nests?\b)", lambda m, t: m.group(0) if _qualified(t, m) else _cap(m.group(0), "gluten-free noodle ")), (r"\budon\b(?! noodles?)", plain("rice noodle")),
        (r"\britz (?=(?:gluten-free )?crackers?\b)", lambda m, t: ""), (r"\britz\b", brand("gluten-free crackers")), (r"\brice krispies\b", brand("gluten-free crisped rice")),
        (r"\bshoyu\b", plain("tamari")),
        (r"\b(a |an |the )?(very lightly |lightly |well |generously |liberally |heavily )?floured "
         r"(clean |cool |dry |wooden |marble |large )?(work surface|work top|worktop|surface|board|counter|countertop|"
         r"bench|table)\b",
         lambda m, t: _cap(m.group(0), f"{m.group(1) or ''}{(m.group(3) or '')}{m.group(4)} dusted with gluten-free flour")),
        (r"\b(very lightly |lightly |well |generously |liberally )?floured "
         r"(?!(?:and|or|with|then|in|on|to|the|a|an|until|for|is|it|side|sides|all)\b)([a-z]+)\b",
         lambda m, t: _cap(m.group(0), f"{m.group(2)} dusted with gluten-free flour")),
        # Anything else "floured" (e.g. "a greased and floured 9x13-inch pan").
        (r"\bfloured\b(?! \(use)", lambda m, t: m.group(0) + " (use gluten-free flour)"),
        (r"\b(plain |all-purpose |all purpose |wheat |white |00 |\"00\" |cake |bread |strong |wholemeal |whole wheat |self-raising )?flours?\b", flour),
        (r"\b(warm |hot |toasted |thin |soft )*((?:pitt?a|naan|lavash|flat|roti|chapp?att?h?i|injera|paratha|pide) ?breads?|pittas?|pitas?|naans?|lavash|"
         r"chapp?att?h?is?|pide|rotis?|parathas?|bhaturas?|puris?|kulchas?|injera|tortilla wraps?)\b",
         lambda m, t: m.group(0) if (_qualified(t, m) or ("injera" in m.group(0).lower() and "teff-flour" in ids))
         else _cap(m.group(0), "gluten-free flatbread")),
        (r"\b(?:crusty |warm |fresh )*(?:rye|sourdough|wholemeal|white|brown|granary)(?:, (?:rye|sourdough|wholemeal|white|brown|granary))*,? (?:or|and) (?:rye|sourdough|wholemeal|white|brown|granary) (?:bread|loaf|rolls)\b",
         plain("gluten-free bread")),
        (r"\b(?:whole[- ]?wheat|wholemeal) (?=(?:hamburger |burger |hot dog |sandwich |dinner )?(?:bread|biscuits?|crackers?|tortillas?|pasta|spaghetti|noodles|buns?|rolls?|pittas?|pitas?|flour|toast|digestive|graham|english|muffins?|wraps?|pastry)\b)", lambda m, t: ""),
        (r"\bbrioche\b(?! (?:buns?|rolls?|loaf|loaves)\b)( (?:slices|bread|toast))?",
         lambda m, t: m.group(0) if _qualified(t, m) else _cap(m.group(0), "gluten-free bread" + (" slices" if m.group(1) and "slices" in m.group(1).lower() else ""))),
        # Bread is always named as gluten-free: a gluten-free bread line doesn't excuse "serve with rye bread".
        (r"\b(crusty |warm |good |fresh |toasted |grilled |rustic |dark |white |black |country |sourdough |rye |"
         rf"day-old |stale |thick |sliced |plenty of |french )*((?:{KIND})+)?(bread|breads|baguettes?|bread rolls?)\b",
         lambda m, t: m.group(0) if _qualified(t, m) else _cap(m.group(0), f"gluten-free {(m.group(2) or '').lower()}bread")),
        (rf"\b(soft |crusty |burger |hamburger |kaiser |mantou |slider |sandwich |sesame |brioche |hot dog |white |brown |long |round |small |large |{KIND})*(buns?|loaf|loaves)\b(?! (tin|pan))",
         unless_covered("bun", lambda m: "gluten-free " + m.group(0).lower())),
        (r"\b(?:corn )?tortilla chips\b(?! \(check)", unless_covered("-", "corn tortilla chips (check the label)")),
        (r"\b(flour )?tortillas?\b", (lambda m, t: m.group(0)) if omelette else unless_covered("tortilla", lambda m: "corn tortilla" + ("s" if m.group(0).endswith("s") else ""))),
        (r"\b(pearl )?couscous\b", unless_covered("-", grain)),
        (r"\b(fine |coarse )?bulg(?:h?u|h?a)r( wheat)?\b|\bcracked wheat\b|\bwheat berries\b", unless_covered("-", grain)),
        (r"\b(pearl )?barley\b|\b(?:cracked )?(?:farro|freekeh|spelt|emmer|einkorn|kamut|triticale)\b(?: (?:brown )?rice\b)?", unless_covered("-", grain)),
        (r"\b(whole |the )?wheat\b", unless_covered("-", lambda m: (m.group(1) or "") + grain)),
        (r"\bpanko( breadcrumbs)?\b",
         lambda m, t: m.group(0) if _qualified(t, m) else _cap(m.group(0), "gluten-free breadcrumbs")),
        (r"\bbreadcrumbs\b", unless_covered("breadcrumb", "gluten-free breadcrumbs")),
        (r"\bsemolina (couscous|quinoa|rice|grains?)\b", lambda m, t: m.group(1)),
        # In a converted couscous dish the semolina IS the grain (now quinoa); elsewhere it's for dusting.
        (r"\bsemolina\b", unless_covered("-", "quinoa" if "quinoa" in ids else "fine polenta")),
        (r"\b(buttered )?(filo|phyllo)\b(?! pastry)",
         lambda m, t: m.group(0) if _qualified(t, m) else _cap(m.group(0), (m.group(1) or "") + "gluten-free filo")),
        (r"\bramen\b", unless_covered("ramen", "gluten-free ramen")),
        (r"\bcrouton\b", unless_covered("-", "gluten-free crouton")),
        (r"\bcroutons\b", unless_covered("-", "gluten-free croutons")),
        (r"\b(egg |wheat |ramen |udon |soba )?noodles\b", unless_covered("noodle", "rice noodles")),
        (rf"\bpasta\b{NOT_PASTA}", unless_covered("pasta", "gluten-free pasta")),
        (r"\b(spaghetti|linguine|tagliatelle|fettuccine|penne|macaroni|pappardelle|rigatoni|fusilli)\b",
         lambda m, t: m.group(0) if (scan.COVERED_BY.get(m.group(0).lower(), {"gf-pasta", "gf-spaghetti"}) & ids
                                     or _qualified(t, m))
         else _cap(m.group(0), "gluten-free " + m.group(0).lower())),
        (r"\borzo\b", unless_covered("-", "gluten-free orzo")),
        (r"\b(potato |spinach |ricotta |pumpkin )?gnocchi\b", unless_covered("gnocchi", lambda m: "gluten-free " + m.group(0).lower())),
        (r"\b(shortcrust |puff |filo |phyllo )?(pastry|pastries)\b",
         lambda m, t: m.group(0) if ({"gf-pastry", "gf-flour"} & ids or _qualified(t, m))
         else _cap(m.group(0), "gluten-free " + m.group(0).lower())),
        # Bought products are always named as gluten-free, even when the ingredient line already is.
        (r"\s*\bor langue de chat\b", lambda m, t: ""),
        (r"\b(lobster |nut |crab )(crackers?)\b", lambda m, t: m.group(0)),   # tools, not food
        (rf"\b(digestive |graham |shortbread |milk |(?:{KIND})+)?(biscuits?|crackers?|cookies)\b",
         lambda m, t: m.group(0) if (_qualified(t, m) or ("gf-flour" in ids and not m.group(1)))
         else _cap(m.group(0), "gluten-free " + m.group(0).lower())),
        (r"\b(savoiardi|ladyfingers|sponge fingers)\b",
         lambda m, t: m.group(0) if _qualified(t, m) else _cap(m.group(0), "gluten-free sponge fingers")),
        (r"\b(dark |pale |light |brown )?(beers?|ales?|lager|stout|guinness)\b",
         lambda m, t: m.group(0) if _qualified(t, m) else _cap(m.group(0), "gluten-free beer")),
        (r"\bmalt([- ])vinegar\b", lambda m, t: _cap(m.group(0), f"cider{m.group(1)}vinegar")),
        (r"\bhoisin( sauce)?\b", lambda m, t: m.group(0) if _qualified(t, m) else _cap(m.group(0), "gluten-free hoisin")),
        (r"\boyster sauce\b", lambda m, t: m.group(0) if _qualified(t, m) else _cap(m.group(0), "gluten-free oyster sauce")),
        (r"\bsoba( noodles?)?\b", lambda m, t: m.group(0) if _qualified(t, m) else _cap(m.group(0), "rice noodles")),
        (r"\bworcestershire( sauce)?\b", unless_covered("-", "gluten-free Worcestershire sauce")),
    ]


NUTTY = r"(?:hazelnut|walnut|almond|pecan|nut)s?"


def nut_rules(ids, ing_by_id):
    seed = ("sunflower seed" if {"sunflower-seeds", "sunflower-butter"} & ids
            else "pumpkin seed" if "pumpkin-seeds" in ids else "toasted seed")
    seeds = f"{seed}s" if seed != "toasted seed" else "toasted seeds"
    return [
        (r"(?<!nut-free )\b(?:gluten-free )?(granola|muesli|trail mix)\b",
         lambda m, t: m.group(0) if scan.NUT_COVERED_BY.get(m.group(1).lower(), set()) & ids else _cap(m.group(0), "nut-free " + m.group(0).lower())),
        (r"\b(filberts?|cobnuts?)\b", lambda m, t: _cap(m.group(0), seeds)),
        # A smell or a colour isn't an ingredient: "at the first scent of toasty hazelnut", "hazelnut-scented butter".
        (rf"\b(scents?|smells?|aromas?|whiffs?|hints?|notes?) of (?:toasty |toasted |roasted |roasting )*{NUTTY}\b(?! (?:oil|flour|butter|paste))", lambda m, t: _cap(m.group(0), f"nutty {m.group(1)}")),
        (rf"\b(?:toasty |toasted |roasted )*{NUTTY}[ -](aromas?|scents?|smells?|notes?|scented|brown|coloured|like)\b", lambda m, t: _cap(m.group(0), "nutty" + ("" if m.group(1) == "like" else (" " if m.group(1)[-1] != "d" else "-") + m.group(1)))),
        (r"\balmond[- ]flavou?red\b", lambda m, t: _cap(m.group(0), "vanilla-flavoured")),
        (r"\b(peanut|groundnut)s (?=butter|paste|sauce|soup|stew)", lambda m, t: m.group(1) + " "),
        (r"\bnut(?= (?:mix|mixture|roast|loaf|crust|topping|filling|milk|cream|paste)\b)", lambda m, t: _cap(m.group(0), seed.split()[-1])),
        (r"\b(ground |toasted )?(almond|hazelnut|walnut|pistachio|nut) (flour|meal)\b", lambda m, t: _cap(m.group(0), f"ground {seeds}")),
        (r"\bground (almonds|hazelnuts|walnuts|pistachios)\b", lambda m, t: _cap(m.group(0), f"ground {seeds}")),
        (r"\s*\bor amarett[oi]( biscuits)?\b", lambda m, t: ""),
        (r"\bamarett[oi]( biscuits)?\b", lambda m, t: _cap(m.group(0), "gluten-free sponge fingers")),
        (r"\b((sunflower|pumpkin) seeds? |(almond|hazelnut|walnut|pistachio|nut) )?praline\b",
         lambda m, t: _cap(m.group(0), f"{seed} praline")),
        # The converter may already have written "sunflower seeds flour" for "hazelnut flour".
        (r"\b(toasted )?(sunflower|pumpkin) seeds? (flour|meal)\b", lambda m, t: _cap(m.group(0), f"ground {m.group(2)} seeds")),
        # Alternatives offered in notes: "(peanut, vegetable, or grapeseed)".
        (r"\b(peanut|groundnut)( oil)?(, or |, | or )", lambda m, t: ""),
        (r"(, or |, | or )(peanut|groundnut)( oil)?\b", lambda m, t: ""),
        (r"\b(peanut|groundnut) oil\b", lambda m, t: _cap(m.group(0), "vegetable oil")),
        (r"\b(almond|hazelnut|walnut|pistachio|macadamia|pecan|cashew|nut) oils?\b", lambda m, t: _cap(m.group(0), "sunflower oil")),
        (r"\balmond milk\b", lambda m, t: _cap(m.group(0), "soya milk")),
        # A nut used as an adjective: "walnut sauce" -> "pumpkin seed sauce".
        (r"\b(walnut|almond|hazelnut|pistachio|cashew|pecan|macadamia|pine ?nut)s?\b"
         r"(?= (sauce|cream|paste|butter|dressing|crust|top|topping|filling|mixture|crumb|crumble|pesto|milk|brittle|"
         r"crunch|garnish|dacquoise|cake|tart|biscuits?|cookies|bread|stew|soup|loaf|rolls?|buns?|muffins?|bars?|balls?|pie|pudding|scones?|brownies|pancakes|waffles|macaroons?|meringues?|salad|fudge|torte|roast))",
         lambda m, t: _cap(m.group(0), seed)),
        (r"\b(smooth |crunchy |natural )?(peanut|groundnut) (butter|paste)\b", lambda m, t: _cap(m.group(0), "sunflower seed butter")),
        (r"\b(peanut|groundnut)s?\b(?= (sauce|dressing|mixture|stew|soup|gravy|base|cream))",
         lambda m, t: _cap(m.group(0), "sunflower seed")),
        (r"\b(roasted |toasted |crushed |chopped |salted |raw )*(peanuts|groundnuts)\b",
         lambda m, t: _cap(m.group(0), f"toasted {seed}s")),
        (r"\b(flaked |slivered |sliced |blanched |toasted |chopped |ground |whole |roasted |sweet |bitter )*"
         r"(almonds?|walnuts?|pecans?|hazelnuts?|pistachios?|cashews?|macadamias?|pine ?nuts?)\b",
         lambda m, t: _cap(m.group(0), seeds)),
        (r"\b(peanut|groundnut)s?\b", lambda m, t: _cap(m.group(0), f"{seed}" + ("s" if m.group(0).lower().endswith("s") else ""))),
        (r"\b(toasted |chopped |mixed |roasted )*nuts\b", lambda m, t: _cap(m.group(0), seeds)),
    ]


def rewrite(text, rules, recipe_id):
    if not text:
        return text
    t, kept = _protect(text, recipe_id)
    for rx, fn in rules:
        t = re.sub(rx, lambda m: fn(m, t), t, flags=re.I)
    return _once(_restore(t, kept))


def _once(t):
    """Two words can become the same one: "roti or naan" -> "gluten-free flatbread or gluten-free flatbread"."""
    t = re.sub(r"\b(gluten-free|toasted|ground|roasted|chopped|quinoa|rice|brown rice|seeds)(?: \1)+\b", r"\1", t, flags=re.I)
    t = re.sub(r"\b(toast|roast|dry[- ]roast|dry[- ]fry)((?:ing)? (?:the |your |all )?)toasted (?=(?:sunflower |pumpkin )?seeds\b)", r"\1\2", t, flags=re.I)       # "toast the toasted seeds"
    t = re.sub(r"\btoasted, (\w+) toasted\b", r"toasted, \1", t, flags=re.I)
    t = re.sub(r"\b(?:toasted )?(sunflower|pumpkin) seeds (butter|paste|sauce|dressing|soup|stew|brittle)\b", r"\1 seed \2", t, flags=re.I)
    t = re.sub(r"\b((?:toasted )?(?:(?:sunflower|pumpkin) )?seeds) (?:slices|halves|slivers|flakes|kernels|cut in slips)\b", r"\1", t, flags=re.I)
    t = re.sub(r"\b((?:toasted )?(?:sunflower|pumpkin) seeds)(?:,? (?:or |and )?\(?\1\)?)+", r"\1", t, flags=re.I)
    t = re.sub(r"\bmiso and chilli flakes and miso\b", "miso and chilli flakes", t, flags=re.I)
    t = re.sub(r"\btamari(?:,? and|,) (?:light|dark) tamari\b|\b(?:light|dark) tamari\b", "tamari", t, flags=re.I)
    return re.sub(r"\b(gluten-free [a-z]+(?: noodles| sauce| crumbs)?)(?:(?:,| or| and|, or|, and) \1\b)+", r"\1", t, flags=re.I)


SMALL_WORDS = {"a", "al", "alla", "an", "and", "au", "con", "de", "di", "en", "for", "from", "in", "la", "le", "of", "on", "or", "the", "to", "with"}


def safe_name(recipe, gf, nf, ids, ing_by_id):
    """A dish keeps its own name, with "(gluten-free)" after it if a word in it would otherwise worry a coeliac.
    Only foods that really became something else change: couscous salad -> quinoa salad, walnut loaf -> pumpkin seed loaf."""
    name = recipe["name"]
    m = re.search(r"\s*\((gluten|nut)[^)]*\)$", name, re.I)
    base, label = (name[:m.start()], m.group(0)) if m else (name, "")
    new = rewrite(base, nut_rules(ids, ing_by_id), recipe["id"]) if nf else base
    if gf:
        grain = "quinoa" if "quinoa" in ids else "brown rice" if "brown-rice" in ids else "rice"
        rules = [(r"\b((pearl |israeli |giant )?couscous|cracked wheat|bulg(?:h?u|h?a)r( wheat)?|(pearl )?barley|farro|freekeh|spelt|emmer|wheat berries)\b", grain),
                 (r" ?\(wheat[- ]based\)", ""), (r"\b(whole[- ]?(wheat|meal)|wheat|rye|semolina|graham) (?=\w)", ""), (r"\bwheat\b", grain), (r"\bflour tortillas?\b", "corn tortillas"), (r"\b(guinness|stout|ale|lager)\b", "beer")]
        if "rice-noodles" in ids:
            rules.append((r"\b(soba|udon|ramen|egg|wheat) noodles?\b|\b(soba|udon)\b", "rice noodles"))
        for rx, rep in rules:
            new = re.sub(rx, lambda m: _cap(m.group(0), rep) if rep else "", new, flags=re.I)
    words = base.split()
    if new != base:
        new = new[:1].upper() + new[1:].strip()
        if sum(w[:1].isupper() for w in words) >= .6 * len(words) and len(words) > 1:      # Title Case stays Title Case
            new = " ".join(w if w.lower() in SMALL_WORDS else w[:1].upper() + w[1:] for w in new.split())
            new = re.sub(r"\b(Sunflower|Pumpkin|Toasted) Seeds (?=[A-Z])", r"\1 Seed ", new)
    if gf and not re.search(r"gluten", name, re.I) and scan.scan_recipe({**recipe, "name": new, "description": "", "steps": [], "ingredients": [{"id": i} for i in ids]}, ing_by_id):
        label = " (gluten- & nut-free)" if label else " (gluten-free)"
    return new + label


# ------------------------------------------------------------------ the whole recipe

def _facts(recipe, ing_by_id):
    main = [ing_by_id[l["id"]] for l in recipe["ingredients"] if not l.get("optional")]
    return not any(_gluten(i) for i in main), not any(_nuts(i) for i in main)


def _words(s):
    return {re.sub(r"s$", "", w) for w in re.findall(r"[a-z]+", s.lower())}


def make_text_safe(recipe, ing_by_id):
    """Rewrite a recipe in place. Returns True if anything changed."""
    before = json.dumps(recipe, sort_keys=True, ensure_ascii=False)
    gf, nf = _facts(recipe, ing_by_id)
    if not (gf or nf):
        return False
    rid = recipe["id"]

    seeds_before = len(re.findall(r"\bseeds\b", " ".join([recipe.get("description") or ""] + recipe.get("steps", [])), re.I))

    # 1. Optional extras.
    lines = []
    for line in recipe["ingredients"]:
        ing = ing_by_id[line["id"]]
        if line.get("optional") and ((gf and _gluten(ing)) or (nf and _nuts(ing))):
            table = OPTIONAL_GF if (gf and _gluten(ing)) else OPTIONAL_NF
            repl = table.get(line["id"], None)
            if repl is None or (gf and _gluten(ing_by_id[repl])) or (nf and _nuts(ing_by_id[repl])):
                continue   # drop it; the words are fixed below
            note = line.get("note") or ""
            line = {**line, "id": repl, "note": swap_note(repl, note) or ("to serve" if re.search(r"\bserv", note, re.I) else "")}      # not "Rice noodles (egg noodles, to serve)"
            if not line["note"]:
                del line["note"]
        lines.append(line)
    recipe["ingredients"] = lines
    ids = {l["id"] for l in lines}

    omelette = recipe.get("cuisine") == "spanish" and "eggs" in ids   # a Spanish tortilla, not a flatbread
    rules = (nut_rules(ids, ing_by_id) if nf else []) + (gluten_rules(ids, ing_by_id, omelette, {l["id"] for l in lines if not l.get("optional")}) if gf else [])

    # 2. Words. A converted version's description ends with the stated swaps; keep those as written.
    desc = recipe.get("description") or ""
    m = re.search(r"\s*This (gluten|nut)[^.]*version (uses|leaves)[^.]*\.$", desc)
    head, tail = (desc[:m.start()], desc[m.start():]) if m else (desc, "")
    recipe["description"] = rewrite(head, rules, rid) + tail
    recipe["name"] = safe_name(recipe, gf, nf, ids, ing_by_id)
    for line in recipe["ingredients"]:
        if line.get("note"):
            line["note"] = rewrite(line["note"], rules, rid)
            if "convertedFrom" in recipe and line["id"].startswith(("gf-", "rice-noodles", "tamari")) and _words(line["note"]) <= _words(ing_by_id[line["id"]]["name"]):
                del line["note"]                  # "Gluten-free flour (gluten-free flour)"
    recipe["steps"] = [rewrite(s, rules, rid) for s in recipe.get("steps", [])]

    # Words that now ask for gluten-free flour need it on the list (as an optional dusting).
    text = " ".join([recipe["description"]] + recipe["steps"])
    if gf and "gluten-free flour" in text.lower() and not ({"gf-flour"} & ids):
        recipe["ingredients"].append({"id": "gf-flour", "qty": 2, "unit": "tbsp", "optional": True,
                                      "note": "for dusting"})
    if gf and re.search(r"\btamari\b", " ".join(recipe["steps"]), re.I) and "tamari" not in ids:
        recipe["ingredients"].append({"id": "tamari", "qty": 1, "unit": "tbsp", "optional": True, "note": "to taste"})
    # Words now say "seeds" where nuts were (often an optional garnish that was dropped): list them.
    if nf and len(re.findall(r"\bseeds\b", text, re.I)) > seeds_before and not ({"sunflower-seeds", "pumpkin-seeds", "mixed-seeds",
                                                            "sunflower-butter", "sesame-seeds"} & ids):
        recipe["ingredients"].append({"id": "mixed-seeds", "qty": 2, "unit": "tbsp", "optional": True,
                                      "note": "toasted, to scatter (instead of nuts)"})
    return json.dumps(recipe, sort_keys=True, ensure_ascii=False) != before


def drop_chat(recipe, ing_by_id):
    """The introduction and the notes can lose a sentence that still mentions gluten or nuts ("similar to Nutella",
    "made for the 2006 beer challenge"); the method and the name can't."""
    for where, _, _ in scan.scan_recipe(recipe, ing_by_id):
        if where == "description":
            m = re.search(r"\s*This (gluten|nut)[^.]*version (uses|leaves)[^.]*\.$", recipe["description"])
            head, tail = (recipe["description"][:m.start()], m.group(0)) if m else (recipe["description"], "")
            bare = {**recipe, "name": "", "steps": [], "ingredients": [{k: v for k, v in l.items() if k != "note"} for l in recipe["ingredients"]]}
            keep = [s for s in re.split(r"(?<=[.!?])\s+(?=[A-Z])", head) if not scan.scan_recipe({**bare, "description": s}, ing_by_id)]
            recipe["description"] = (" ".join(keep) + tail).strip()
        elif where.startswith("note on "):
            for line in recipe["ingredients"]:
                if line.get("note") and line["id"] == where[8:]:
                    bare = {**recipe, "name": "", "description": "", "steps": []}
                    parts = [p for p in line["note"].split("; ") if not scan.scan_recipe({**bare, "ingredients": [{**l, "note": p if l is line else ""} for l in recipe["ingredients"]]}, ing_by_id)]
                    line["note"] = "; ".join(parts)
                    if not line["note"]:
                        del line["note"]


def apply_fixes(recipe, ing_by_id):
    """Hand-reviewed per-recipe fixes. Returns 'drop' if the recipe should be removed."""
    fix = FIXES["fixes"].get(recipe["id"])
    if not fix:
        return None
    if fix.get("drop"):
        return "drop"
    for field in ("name", "description"):
        for rx, rep in fix.get("subs", []):
            recipe[field] = re.sub(rx, rep, recipe.get(field) or "")
    recipe["steps"] = [s for s in recipe.get("steps", [])]
    for rx, rep in fix.get("subs", []):
        recipe["steps"] = [re.sub(rx, rep, s) for s in recipe["steps"]]
        for line in recipe["ingredients"]:
            if line.get("note"):
                line["note"] = re.sub(rx, rep, line["note"])
    for drop_id in fix.get("removeIngredients", []):
        recipe["ingredients"] = [l for l in recipe["ingredients"] if l["id"] != drop_id]
    for line in fix.get("addIngredients", []):
        if line["id"] not in {l["id"] for l in recipe["ingredients"]}:
            recipe["ingredients"].append(dict(line))
    for old, new in fix.get("swapIngredients", {}).items():
        for line in recipe["ingredients"]:
            if line["id"] == old:
                line["id"] = new
    return None
