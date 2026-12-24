"""Read the Wikibooks Cookbook (CC BY-SA 4.0) into the importer's common format.

    python tools/import_wikibooks.py raw/wikibooks/pages.json      (prints a summary)

pages.json is made by tools/fetch_wikibooks.py. The wikitext is only ever
treated as text.
"""

import collections
import html
import json
import re
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from recipe_text import (SOMEONE_ELSES, TITLE_FIXES, british, celsius, estimate_times, full_stop, parse_line, parse_minutes, plain_numbers, tell_waiting_apart,  # noqa: E402
                         tidy_minutes, clean_steps, DUR, _time_words)

SOURCE = {"name": "Wikibooks Cookbook", "licence": "CC BY-SA 4.0"}

# ------------------------------------------------------------------ wikitext -> text


def _template(m):
    parts = [p.strip() for p in m.group(1).split("|")]
    name = parts[0].lower().replace("_", " ").strip()
    args = [p for p in parts[1:] if "=" not in p]
    if name in ("convert", "cvt") and len(args) >= 4 and args[1].lower() in ("-", "–", "to", "or", "and", "x", "by", "×"):      # {{convert|2|-|3|lb|kg}}
        unit = {"f": "°F", "c": "°C"}.get(args[3].lower().lstrip("°"), " " + args[3])
        return f"{args[0]}{'–' if args[1] in '-–' else ' ' + args[1] + ' '}{args[2]}{unit}"
    if name in ("convert", "cvt") and len(args) >= 2:
        unit = {"f": "°F", "c": "°C"}.get(args[1].lower(), " " + args[1])
        return f"{args[0]}{unit}"
    if name.startswith("#invoke:temperature") and len(args) >= 2:
        return f"{args[1]}°{args[0].upper()}"
    if name in ("fraction", "frac", "sfrac"):
        nums = [a for a in args if a]
        return f"{nums[0]}/{nums[1]}" if len(nums) == 2 else f"{nums[0]} {nums[1]}/{nums[2]}" if len(nums) == 3 else ""
    if name == "lang" and len(args) >= 2:
        return args[1]
    if name in ("nowrap", "small", "nobr") and args:
        return args[0]
    if name in ("g", "kg"):
        return name
    if name == "!":
        return "|"
    return " "


def wiki_text(s):
    s = re.sub(r"(?s)<!--.*?-->", " ", s)
    s = re.sub(r"(?is)<ref[^>/]*/>|<ref[^>]*>.*?</ref>", " ", s)
    s = re.sub(r"(?is)<gallery.*?</gallery>", " ", s)
    for _ in range(4):
        new = re.sub(r"\{\{([^{}]*)\}\}", _template, s)
        if new == s:
            break
        s = new
    s = re.sub(r"(?i)\[\[\s*(?:file|image|category)\s*:(?:[^\[\]]|\[\[[^\]]*\]\])*\]\]", " ", s)
    s = re.sub(r"\[\[\s*:?(?:[a-z]{2,3}|simple)(?:-[a-z]+)?\s*:[^\]|]*\]\]", " ", s)       # the same page in another language
    s = re.sub(r"\[\[([^\]|]*)\|([^\]]*)\]\]", r"\2", s)
    s = re.sub(r"\[\[(?:[Cc]ookbook:|:?w:|wikipedia:)?([^\]]*)\]\]", r"\1", s)
    s = re.sub(r"\[(?:https?:)?//\S+\s+([^\]]*)\]", r"\1", s)
    s = re.sub(r"\[?https?://\S+\]?", " ", s)
    s = re.sub(r"'{2,}", "", s)
    s = re.sub(r"(?i)<br\s*/?>", " ", s)
    s = re.sub(r"</?[A-Za-z][^>]*>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"__[A-Za-z]+__", " ", s)
    return re.sub(r"[ \t\u00a0]+", " ", s)


def summary_params(w):
    """The {{Recipe summary}} box as a dict."""
    m = re.search(r"(?i)\{\{\s*recipe ?summary", w)
    if not m:
        return {}, w
    depth, i = 0, m.start()
    while i < len(w):
        if w.startswith("{{", i):
            depth, i = depth + 1, i + 2
        elif w.startswith("}}", i):
            depth, i = depth - 1, i + 2
            if depth == 0:
                break
        else:
            i += 1
    box = w[m.end():i - 2]
    out = {}
    # split on | outside [[...]] and {{...}}
    parts, buf, d = [], "", 0
    for tok in re.split(r"(\[\[|\]\]|\{\{|\}\}|\|)", box):
        if tok in ("[[", "{{"):
            d += 1
        elif tok in ("]]", "}}"):
            d -= 1
        if tok == "|" and d <= 0:
            parts.append(buf)
            buf = ""
        else:
            buf += tok
    parts.append(buf)
    for p in parts:
        k, eq, v = p.partition("=")
        if eq and v.strip():
            out[k.strip().lower()] = v.strip()
    return out, w[:m.start()] + w[i:]


def sections(w):
    """[(level, heading, text)]; the first has heading ''."""
    out, level, head, buf = [], 1, "", []
    for line in w.splitlines():
        m = re.match(r"^(=+)\s*(.*?)\s*\1\s*$", line.strip())
        if m:
            out.append((level, head, "\n".join(buf)))
            level, head, buf = len(m.group(1)), wiki_text(m.group(2)).strip(), []
        else:
            buf.append(line)
    out.append((level, head, "\n".join(buf)))
    return out


def table_rows(text):
    """Ingredient tables: rows of [ingredient, count, volume, weight]."""
    rows = []
    for tab in re.findall(r"(?s)\{\|(.*?)\n\|\}", text):
        heads = []
        for chunk in re.split(r"\n\|-[^\n]*", tab):
            hs = [re.sub(r"^[^|\[]*\|(?!\|)", "", h) for h in re.findall(r"(?m)^!\s*(.*)$", chunk)]
            if hs:
                hs = [x for h in hs for x in h.split("!!")]
                heads = [wiki_text(h).strip().lower() for h in hs]
            cells = []
            for line in chunk.splitlines():
                if line.startswith("|") and not line.startswith(("|}", "|+", "|-")):
                    for c in re.split(r"\|\|", line[1:]):
                        c = re.sub(r"^\s*(?:(?:style|align|colspan|rowspan|class|width)\s*=[^|]*)\|", "", c)
                        cells.append(c)
                elif cells and line.strip() and not line.startswith("!"):
                    cells[-1] += " " + line
            if cells and any(c.strip() for c in cells):
                rows.append((heads, [wiki_text(c).strip() for c in cells]))
    return rows


# ------------------------------------------------------------------ what kind of dish

SKIP_FOR = re.compile(r"^(beverages|sauces and condiments|spice mixes|soda pop|salad dressing|alcoholic beverages|tea and tisanes|"
                      r"smoothies|whipped cream|frosting and icing|dough|barbecue sauce|broth and stock|chai|lemonade|juice|lassi|"
                      r"cocktails|mayonnaise|plant milk|milkshakes|pickles|gravy|pie dough|filling|fruit preserves|pizza dough|"
                      r"ketchup|hot chocolate|hot sauce|syrup|mulling spice|clarified butter|croutons|puff pastry|buttercream|"
                      r"food coloring|beer|brown sauce|b.chamel sauce|chili powder|marshmallow|choux dough|aioli|applesauce|bacon|"
                      r"prepared mustard|butter|gluten-free flour|stuffing and dressing|chutney|pasta sauce|marinara sauce|pesto|zhug|batters|kimchi)$", re.I)
KEEP_ANYWAY = re.compile(r"(soup|stew|salad(?! dressing)|curry|casserole|pie(?! dough)|cake|risotto|chili(?! powder)|dessert|pudding|main)", re.I)
SKIP_CAT = re.compile(r"(beverage|sauce|spice mix|marinade|dressing|dough|frosting|filling|broth and stock|condiment|chutney|smoothie|"
                      r"beverages|syrup|pickle|stuffing|cocktail|tea recipes|juice|preserve|whipped|caramel recipes|icing|seasoning|rub recipes)", re.I)
SKIP_TITLE = re.compile(r"\b(cannabis|marijuana|hash(ish)? (brownie|butter)|dog (food|biscuit|treat)s?|pet |play ?dough|turtle|spice mix|"
                        r"spice rub|dry rub|marinade|dressing|syrup|frosting|icing|glaze|vinaigrette|extract|seasoning|stock|broth|"
                        r"egg wash|wine|liqueur|lemonade|punch|cocktail|smoothie|milkshake|latte|cocoa|coffee|kombucha|kefir|"
                        r"template|substitute|flour (mix|blend)|baking mix|masala powder|curry powder|curry paste|ghee|vodka|beer|mead|soda|ginger ale)\b", re.I)

MEALS = [  # first match wins, on the box category + categories
    (r"breakfast|pancake|waffle|porridge|omelet|crêpe|oatmeal|scrambled", ["breakfast"]),
    (r"dessert|cake|cookie|brownie|pudding|confection|custard|pastries|pastry|ice cream|frozen dessert|meringue|cheesecake|pie and tart|popsicle|"
     r"pies and tarts|mousse|fudge|cobbler|crumble|candy|sweet(?! ?(?:potato|corn|pepper|chilli|chili)| and | & |-and-)|muffin|scone|bars|halva|trifle", ["dessert"]),
    (r"soup|chowder|borscht|gazpacho", ["lunch", "dinner"]),
    (r"bread|flatbread|biscuit|swallow|cornbread|focaccia|crackers", ["side", "snack"]),
    (r"appetizer|snack|\bdips?\b|salsa|guacamole|fritter|hummus|spread|jerky|popcorn|crisps|trail mix|coconut flakes", ["snack", "side"]),
    (r"side dish|(?<!meat and )vegetables?(?! (?:stew|soup|curry|pie|casserole|lasagne|biryani|chilli|chili|dish))|potato salad", ["side"]),
    (r"salad", ["lunch", "side"]),
    (r"sandwich|panini|burrito|quesadilla|taco|hamburger", ["lunch", "dinner"]),
    (r"main course|stew|curry|casserole|chicken|beef|pork|lamb|duck|turkey|meat|fish|seafood|shrimp|salmon|pasta|rice|risotto|chili|"
     r"pizza|noodle|bean|dal|tofu|egg|dumpling|tortellini|ravioli|gnocchi|cabbage rolls|quesadillas|biryani|dinner|sausage|lasagne", ["dinner", "lunch"]),
]
NOT_DESSERT = re.compile(r"(rice cake|fish cake|fishcake|crab cake|potato cake|corn cake|pancake|yorkshire|black pudding|pease pudding|"
                         r"meat pie|pot pie|chicken|beef|pork|lamb|steak|fish|shepherd|cottage pie|savou?ry|cheese and|onion|spinach|"
                         r"leek|kidney|salmon|crab|tamale|corn pudding|quiche|pasty|pastie|empanada|samosa|bean pie)", re.I)

COUNTRY = {}   # category word -> (our cuisine label for CUISINE, origin shown)
for names, cuisine in [
    ("Nigerian Yoruba Hausa Igbo Efik Tiv Ethiopian Rwandan Liberian Zambian Gambian South-African Ugandan Cameroonian Senegalese "
     "Malawian Chadian Ghanaian Ghanian Tanzanian Kenyan Somali Togolese Zimbabwean Congolese Angolan Cape-Verdean African West-African", "African"),
    ("Algerian Egyptian Libyan Moroccan Tunisian Sudanese North-African", "North African"),
    ("Indian South-Indian South-Asian Sindhi Pakistani Bengali Sylheti Punjabi Nepali Sri-Lankan Tibetan", "Indian"),
    ("Afghan Pashtun Mongolian Uzbek Central-Asian", "Central Asian"),
    ("United-States Southern-U.S. Southwestern Tex-Mex Texas Midwestern-U.S. Louisiana Californian Native-American Canadian "
     "North-American Creole Cajun Hawaiian American Mid-Atlantic-U.S.", "American"),
    ("Italian Italian-American Maltese", "Italian"), ("French Alsatian", "French"), ("Mexican", "Mexican"),
    ("English British Irish Scottish Welsh Cornish Northern-Irish Manx", "British"),
    ("Japanese", "Japanese"), ("Thai", "Thai"), ("Chinese Taiwanese", "Chinese"), ("Korean", "Korean"), ("Vietnamese", "Vietnamese"),
    ("Indonesian Malaysian Filipino Southeast-Asian Cambodian Burmese Javanese Sundanese", "Southeast Asian"),
    ("Middle-Eastern Israeli Jewish-Yemenite Yemeni Yemenite Arabian Iranian Palestinian Lebanese Iraqi Jordanian Armenian Azerbaijani", "Middle Eastern"),
    ("Austrian German Swedish Danish Finnish Dutch European Norwegian Belgian Swiss Portuguese Icelandic Mediterranean Gibraltarian", "European"),
    ("Albanian Polish Bulgarian Russian Hungarian Romanian Ukrainian Czech Lithuanian Slovenian Serbian Croatian Estonian Georgian", "Eastern European"),
    ("Spanish", "Spanish"), ("Greek Cypriot", "Greek"), ("Turkish", "Turkish"),
    ("Caribbean Puerto-Rican Jamaican Cuban Trinidadian-and-Tobagonian Dominican", "Caribbean"),
    ("Brazilian Peruvian Colombian Venezuelan Argentine Uruguayan Chilean South-American Surinamese Central-American Salvadoran Panamanian", "Latin American"),
    ("Australian New-Zealand Jewish Asian East-Asian", "International"),
]:
    for n in names.split():
        COUNTRY[n.replace("-", " ").lower()] = cuisine
BROAD = {"african", "asian", "south asian", "middle eastern", "european", "mediterranean", "united states", "american", "caribbean",
         "north american", "south american", "southeast asian", "east asian", "british", "west african", "north african", "central american", "central asian"}
ORIGIN = {"united states": "United States", "american": "United States", "southern u.s.": "Southern United States", "tex mex": "Tex-Mex", "midwestern u.s.": "United States",
          "south asian": "South Asia", "new zealand": "New Zealand", "trinidadian and tobagonian": "Trinidad and Tobago"}
# Country -> the category word used above.
PLACE = dict(p.strip().split(": ") for p in """
    united states: united states; usa: united states; america: united states; american south: southern u.s.; deep south: southern u.s.; louisiana: louisiana; texas: texas;
    hawaii: hawaiian; new england: united states; canada: canadian; quebec: canadian; nova scotia: canadian;
    nigeria: nigerian; ghana: ghanaian; ethiopia: ethiopian; kenya: kenyan; cameroon: cameroonian; senegal: senegalese; zambia: zambian; malawi: malawian; uganda: ugandan;
    rwanda: rwandan; tanzania: tanzanian; zimbabwe: zimbabwean; congo: congolese; angola: angolan; somalia: somali; liberia: liberian; gambia: gambian; togo: togolese;
    chad: chadian; south africa: south african; west africa: west african; east africa: african; africa: african; north africa: north african; cape verde: cape verdean;
    algeria: algerian; egypt: egyptian; libya: libyan; morocco: moroccan; tunisia: tunisian; sudan: sudanese;
    india: indian; south india: south indian; kerala: south indian; pakistan: pakistani; bangladesh: bengali; bengal: bengali; punjab: punjabi; nepal: nepali;
    sri lanka: sri lankan; tibet: tibetan; afghanistan: afghan; mongolia: mongolian; uzbekistan: uzbek;
    italy: italian; sicily: italian; naples: italian; calabria: italian; malta: maltese; france: french; provence: french; alsace: alsatian; mexico: mexican;
    england: english; britain: british; great britain: british; united kingdom: british; uk: british; ireland: irish; scotland: scottish; wales: welsh; cornwall: cornish;
    japan: japanese; thailand: thai; china: chinese; taiwan: taiwanese; hong kong: chinese; korea: korean; south korea: korean; vietnam: vietnamese;
    indonesia: indonesian; java: javanese; malaysia: malaysian; singapore: malaysian; philippines: filipino; southeast asia: southeast asian; cambodia: cambodian;
    burma: burmese; myanmar: burmese; israel: israeli; iran: iranian; persia: iranian; palestine: palestinian; lebanon: lebanese; iraq: iraqi; jordan: jordanian;
    syria: lebanese; yemen: yemeni; armenia: armenian; azerbaijan: azerbaijani; middle east: middle eastern;
    austria: austrian; germany: german; bavaria: german; sweden: swedish; denmark: danish; finland: finnish; netherlands: dutch; holland: dutch; norway: norwegian;
    belgium: belgian; switzerland: swiss; portugal: portuguese; iceland: icelandic; scandinavia: swedish;
    albania: albanian; poland: polish; silesia: polish; bulgaria: bulgarian; russia: russian; hungary: hungarian; romania: romanian; ukraine: ukrainian;
    czech republic: czech; lithuania: lithuanian; slovenia: slovenian; serbia: serbian; croatia: croatian; estonia: estonian; georgia: georgian;
    spain: spanish; catalonia: spanish; andalusia: spanish; greece: greek; cyprus: cypriot; crete: greek; turkey: turkish;
    caribbean: caribbean; puerto rico: puerto rican; jamaica: jamaican; cuba: cuban; trinidad: trinidadian and tobagonian; dominican republic: dominican; haiti: caribbean;
    barbados: caribbean; brazil: brazilian; peru: peruvian; colombia: colombian; venezuela: venezuelan; argentina: argentine; chile: chilean; suriname: surinamese;
    el salvador: salvadoran; panama: panamanian; ecuador: south american; bolivia: south american; uruguay: uruguayan; south america: south american;
    central america: central american; australia: australian; new zealand: new zealand""".split(";"))
TITLE_CUISINE = [
    (r"\b(masala|tikka|dal|dhal|paneer|biryani|bhaji|samosa|chutney|raita|korma|vindaloo|tandoori|dosa|idli|chana|aloo|curry)\b", "Indian"),
    (r"\b(pasta|spaghetti|lasagn[ae]|risotto|pizza|bruschetta|gnocchi|alfredo|parmigiana|minestrone|tiramisu|panna cotta|bolognese|carbonara|polenta|pesto|focaccia)\b", "Italian"),
    (r"\b(taco|burrito|enchilada|quesadilla|guacamole|salsa|tamales?|mole|pozole|chipotle|fajitas?|tortilla soup)\b", "Mexican"),
    (r"\b(sushi|teriyaki|miso|ramen|udon|tempura|onigiri)\b", "Japanese"), (r"\b(pad thai|tom yum|tom kha)\b", "Thai"),
    (r"\b(stir[- ]fry|chow mein|kung pao|egg drop|wonton|sweet and sour)\b", "Chinese"),
    (r"\b(crêpes?|quiche|ratatouille|soufflé|coq au vin|brûlée|béarnaise|bourguignon|au gratin|clafoutis?)\b", "French"),
    (r"\b(paella|tortilla española|gazpacho)\b", "Spanish"), (r"\b(goulash|borscht|pierogi|stroganoff)\b", "Eastern European"),
    (r"\b(hummus|falafel|tabbouleh|baba gh?anoush|shakshuka|kebab|kabob)\b", "Middle Eastern"),
    (r"\b(tzatziki|moussaka|souvlaki|spanakopita|greek)\b", "Greek"), (r"\b(jerk|jamaican)\b", "Caribbean"), (r"\b(tagine|couscous|harira)\b", "Moroccan"),
    (r"\b(scones?|yorkshire|shepherd'?s pie|cottage pie|trifle|crumble|bubble and squeak|toad in the hole|welsh|scotch egg|bangers)\b", "British"),
    (r"\b(chili|chowder|cornbread|brownies?|barbecue|bbq|casserole|meatloaf|mac(aroni)? and cheese|cobbler|buffalo|sloppy joe|pancakes|"
     r"chocolate chip|snickerdoodle|cookies|coleslaw|jambalaya|gumbo|grits|burgers?|pot pie|pumpkin pie|pecan pie|apple pie)\b", "American"),
    (r"\b(kimchi|bulgogi|korean)\b", "Korean"), (r"\b(schnitzel|strudel|sauerkraut)\b", "German"),
]


# Names that mention a place without coming from there.
NOT_FROM = re.compile(r"\b(?:cornish (?:game )?hens?|french (?:toast|fr(?:y|ies|ied)|dressing|onion dip|bread|loaf|stick|press|cut)|english (?:muffins?|cucumbers?)|italian (?:ice|seasoning|dressing|sausages?|herbs?|bread|parsley)|"
                      r"swiss (?:steak|rolls?|chard|cheese)|german chocolate|russian (?:tea|dressing)|danish (?:blue|pastry)|spanish (?:rice|onions?)|greek yogh?urt|canadian bacon|dutch (?:ovens?|baby|process\w*|cocoa)|"
                      r"irish (?:cream|oats|butter|whiske?y|potato(?:es)?|soda bread)|welsh (?:onions?)|chinese (?:cabbage|five[- ]spice)|japanese (?:eggplants?|pumpkins?|mayonnaise)|thai (?:basil|chill?i(?:es|s)?|chiles?)|"
                      r"mexican (?:cheese|crema|kick)|mongolian|american cheese|tibetan bowl)\b", re.I)
_ADJ = "|".join(sorted((k.replace(" ", "[ -]").replace(".", r"\.") for k in COUNTRY if k not in ("asian", "european", "mediterranean", "jewish", "east asian", "cuban")), key=len, reverse=True))
_LAND = "|".join(sorted((k.replace(" ", "[ -]") for k in PLACE if k not in ("georgia", "jordan", "chad", "texas", "america")), key=len, reverse=True))
_DISH = (r"dish|soup|stew|salad|bread|flatbread|dessert|cake|pastr(?:y|ies)|pie|pudding|sauce|snack|sandwich|biscuits?|cookies?|omelett?e|breakfast|porridge|sweets?|treat|dumplings?|noodles?|rice|curry|"
         r"casserole|condiment|appeti[sz]er|starter|speciality|specialty|delicacy|staple|cuisine|cooking|classic|equivalent|barbecue|sausages?|meatballs?|pancakes?|doughnuts?|fritters?|custard|drink|recipe|kitchen|"
         r"fried dough|main course|side|meal|food")
PLACE_ADJ = re.compile(rf"(?<![\w-])({_ADJ})(?![\w-])", re.I)
IS_FROM = re.compile(rf"\b(?:is|are|was|were)\b(?:(?!\b(?:similar|like|unlike|inspired|with|variant|variation|counterparts?|not|or)\b)[^.;:()]){{0,70}}?(?<![\w-])({_ADJ})(?![\w-])(?:[ ,-]+[^\W\d][\w'-]*){{0,4}}?[ ,-]+(?:{_DISH})\b", re.I)
COMES_FROM = re.compile(rf"\b(?:originat\w*|made|popular|common|commonly|eaten|enjoyed|served|native|famous|staple|known|invented|widely|dish|dessert|soup|stew|bread|snack|region)\b(?:(?!\b(?:similar|like|unlike|inspired)\b)[^.;:()]){{0,45}}?"
                        rf"\b(?:in|from|of|to|across|throughout|within)\s+(?:the\s+)?(?:(?:northern|southern|eastern|western|central|coastal|rural|parts? of|many parts of|island of|city of)\s+)*({_LAND})\b(?!\s+(?:and|or|,))", re.I)
BY_NAME = {}      # recipe name -> category word, from cuisine_fixes.txt
for line in (Path(__file__).resolve().parent / "cuisine_fixes.txt").read_text(encoding="utf-8").splitlines():
    if line.strip() and not line.startswith("#"):
        word, _, names = line.partition(":")
        BY_NAME.update({n.strip().lower(): word.strip() for n in names.split(";") if n.strip()})


def origin_of(key):
    return ORIGIN.get(key, key.title()) if key not in BROAD or key in ORIGIN else ""


def place_recipe(name, desc):
    """(cuisine, origin) from the dish's name or what its description says about it, or None."""
    key = BY_NAME.get(name.lower())
    if not key:
        m = PLACE_ADJ.search(NOT_FROM.sub(" ", name))
        key = m and m.group(1).lower().replace("-", " ")
    if not key:
        text = " ".join(re.split(r"(?<=[.!?])\s+(?=[A-Z])", NOT_FROM.sub(" ", desc or ""))[:2])
        m = IS_FROM.search(text)
        key = m and m.group(1).lower().replace("-", " ")
        if not key:
            m = COMES_FROM.search(text)
            key = m and PLACE[m.group(1).lower().replace("-", " ")]
    return (COUNTRY[key], origin_of(key)) if key else None


def clean_title(t):
    t = re.sub(r"^Cookbook:", "", t)
    t = re.sub(r"\s*\((recipe|[ivx]+|\d+|version \w+)\)\s*$", "", t, flags=re.I)
    t = re.sub(r"\s+(I{1,3}|IV|V|VI{0,3}|IX|X)$", "", t)
    return TITLE_FIXES.get(t.strip(), t.strip())


# Rows and bullets that only name a part of the dish.
HEADING = re.compile(r"(?i)^(?:the |for the )?(?:filling|component \d+|part \d+|cake|cake batter|dough|main dough|final dough|crust|pie crust|toppings?|glaze|"
                     r"icing|frosting|sauce|batter|streusel|crumble|crumb topping|base|pastry|sponge|syrup|custard|marinade|garnish|cream|mousse|"
                     r"ganache|meringue|assembly|poolish|biga|pre-?ferment|starter|levain|soaker|tangzhong|optional|other|vegetables|spices|dry ingredients|"
                     r"wet ingredients|(?:cheese|apple|meat|nut) filling)\s*:?$")
NOTE_HEADS = re.compile(r"note|tip|variation|see also|reference|external|warning|equipment|nutrition|uses|gallery|conversion|further|history|"
                        r"bibliography|source|substitut|storage|video|related|etymology|serving size", re.I)
ING_HEADS = re.compile(r"^(ingredients?|main ingredients?|you will need|what you need)\b", re.I)
STEP_HEADS = re.compile(r"^(procedures?|preparation|directions?|method|instructions?|steps?|cooking|recipe|assembly|how to\b.*)\b", re.I)


# A line in bold is a heading ("Dutch oven method"), and some lines aren't part of the method at all.
HEAD_LINE = re.compile(r"^(?:;\s*)?'{2,5}([^']{2,60}?)'{2,5}\s*:?$|^;\s*([^:]{2,60}):?$")
NOT_A_STEP = re.compile(r"(?i)^(?:\w+ recipes|main (?:recipe|article):.*|see also\b.*|you will need(?: these things)?:?|the timeline for .*:|.*\b(?:reuses|uses) material from\b.*|"
                        r"if storing\b.*\bsection on\b.*|bon app[ée]tit\b.*|enjoy ?[.!]*|category:.*)$")


def to_steps(text):
    """Numbered lists, bullets and paragraphs -> a list of steps."""
    steps, heading = [], ""
    text = re.sub(r"(?s)\{\|.*?\n\|\}", " ", text)
    text = "\n".join("\x01" + (m.group(1) or m.group(2)) if m else l for l in text.splitlines() for m in [HEAD_LINE.match(l.strip())])
    for line in wiki_text(text).splitlines():
        s = line.strip()
        if s.startswith("\x01"):
            heading = "" if re.match(r"(?i)\W*(main (recipe|article)|(also )?see|either|or)\b", s[1:]) else s[1:].strip(" .:")
            continue
        if not s or NOT_A_STEP.match(s.lstrip("#*:; ")):
            continue
        m = re.match(r"^([#*:;]+)\s*(.*)$", s)
        marks, s = (m.group(1), m.group(2).strip()) if m else ("", s)
        s = re.sub(r"^\d+[.)]\s*", "", s).strip()
        if len(s) < 3:
            continue
        if marks and len(marks) > 1 and steps:        # a sub-step joins the step it belongs to
            joiner = " " if steps[-1].endswith((".", "!", ":", "?", ";")) else ". "
            steps[-1] = steps[-1] + joiner + s
        else:
            steps.append(f"{heading}: {s}" if heading else s)
            heading = ""
    return steps


def servings_from(box):
    """(servings or None) from the box."""
    s = plain_numbers(wiki_text(box.get("servings", "")))
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:(?:-|–|to|or)\s*(\d+))?", s)
    if m and not re.search(r"vari|cake|disc|loaf|loaves|pie\b|cup|ml|ounce|oz|gram", s, re.I):
        a, b = float(m.group(1)), float(m.group(2) or m.group(1))
        n = int(round((a + b) / 2)) if b >= a else int(a)
        if 1 <= n <= 60:
            return n
    y = plain_numbers(wiki_text(box.get("yield", "")))
    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:(?:-|–|to|or)\s*(\d+))?\s*(servings?|portions?|people|persons?|plates|bowls?|sandwich(?:es)?|"
                  r"slices|muffins|burgers|pancakes|crêpes|brownies|cupcakes|burritos)", y, re.I)
    if m:
        n = int(round((float(m.group(1)) + float(m.group(2) or m.group(1))) / 2))
        if re.match(r"pancake|crêpe", m.group(3), re.I):
            n = max(1, round(n / 3))
        if 1 <= n <= 60:
            return n
    return None


def times_from(box, steps, n_ing):
    """(prep, cook, wait, estimated?)"""
    ep, ec, ew = estimate_times(steps, n_ing)
    raw = _time_words(re.sub(r"(?i)<\s*/?\s*br\s*/?>", " ; ", wiki_text(re.sub(r"(?i)<\s*/?\s*br\s*/?>", " ; ", box.get("time", "")))))
    if not DUR.search(raw) and not re.fullmatch(r"\s*\d+\s*", raw):
        return max(ep, 5), ec, ew, True
    raw = re.sub(r"(?i)\b(prep\w*|cook\w*|bak\w*|time|rest\w*|ris(?:e|ing)|chill\w*|active|marinat\w*|simmer\w*|soak\w*)\s*,\s*(?=\d)", r"\1 ; ", raw)
    if re.search(r"(?i)\bper (batch|side|pancake|waffle|piece)\b", raw):
        return max(ep, 5), ec or 15, ew, True
    prep = cook = wait = total = 0.0
    labelled = False
    for part in re.split(r"[;|+\n()]|,(?=\s*[A-Za-z])|\bplus\b|\band(?= \w+ ?:)", raw):
        mins = sum(((float(a) + float(b or a)) / 2 if b and float(b) >= float(a) else float(a)) *
                   (1 / 60 if u[0].lower() == "s" else 60 if u[0].lower() == "h" else 1440 if u[0].lower() == "d" else
                    10080 if u[0].lower() == "w" else 43200 if u[:2].lower() == "mo" else 1) for a, b, u in DUR.findall(part))
        if not mins:
            continue
        p = part.lower()
        if re.search(r"divided|spread (out|over)", p):        # "(can be divided over two or three days)"
            continue
        if re.search(r"total", p):
            total, labelled = mins, True
        elif re.search(r"chill|cool|marinat|rest|rise|rising|soak|proof|prov|freez|stand|set\b|ferment|refrig|inactive|wait|dry", p):
            wait, labelled = wait + mins, True
            total -= mins if "includ" in p else 0          # "2 hours (including 1 hour resting)"
        elif re.search(r"prep|active|hands", p):
            prep, labelled = prep + mins, True
        elif re.search(r"cook|bak|simmer|roast|fry|grill|boil|steam|brais|oven|smok", p):
            cook, labelled = cook + mins, True
        else:
            total += mins
    if total <= 0 and not (prep or cook or wait):
        m = re.fullmatch(r"\s*(\d+)\s*", raw)
        total = float(m.group(1)) if m else 0
    if not (prep or cook) and total < 5:                   # only the waiting is stated, or a number that can't be the whole job
        quick = total if total >= 1 and re.search(r"min", raw, re.I) else 0      # "2-3 minutes": the time in the microwave
        return max(ep, 5), quick or ec, tidy_minutes(wait) or ew, True
    if labelled and (prep or cook):
        if total:
            rest = max(0, total - prep - cook - wait)
            if not cook:
                cook = min(rest, max(ec, 0)) or 0
                wait += max(0, rest - cook)
            else:
                wait += rest
        elif not cook and ec:                                # only "Prep: 2 hours", cooking included or not
            cook = ec
            if prep >= 45 and prep >= ep + .7 * ec:
                prep = max(prep - ec, ep)
        prep, cook, wait = tell_waiting_apart(prep or ep, cook, wait, (ep, ec, ew))
        return tidy_minutes(prep), tidy_minutes(cook), tidy_minutes(wait), False
    # One overall figure: split it using the method.
    if ew >= 30 and total >= 1.5 * (ep + ec):              # it includes (some of) the waiting
        return tidy_minutes(ep), tidy_minutes(ec), tidy_minutes(max(ew, wait, total - ep - ec)), False
    if ec >= 10 and total < .6 * (ep + ec) and total <= 1.3 * ec and total >= .5 * ec:       # "18 minutes": just the baking
        return tidy_minutes(ep), tidy_minutes(total), tidy_minutes(max(ew, wait)), False
    if ec >= 240 and total < ec / 4:                       # "25 minutes": without the hours of simmering
        return tidy_minutes(total), tidy_minutes(ec), tidy_minutes(max(ew, wait)), False
    left, w = max(1, total), max(ew if ew >= 30 else 0, wait)
    if left > 240 and left > 2.5 * (ep + ec):              # "3 days": nearly all of it is waiting
        return tidy_minutes(ep), tidy_minutes(ec), tidy_minutes(w + left - ep - ec), False
    if ec <= 0:
        return tidy_minutes(left), 0, tidy_minutes(w), False
    cook = min(ec, left - min(ep, left * .3))              # chopping always takes a share of it
    prep = min(left - cook, max(ep * 1.5, left * .4))
    cook = left - prep
    return max(5 if n_ing > 2 and total > 10 else 1, tidy_minutes(prep)), tidy_minutes(cook), tidy_minutes(w), False


def load(path, part=(0, 1)):
    """Returns (recipes in the common format, skipped [(title, reason)]).
    `part` (k, n) reads only the k-th of n equal runs of pages."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if "Attribution-Share Alike 4.0" not in data["licence"]["text"]:
        raise SystemExit(f"Unexpected licence: {data['licence']}")
    out, skipped = [], []
    k, n, total = *part, len(data["pages"])
    for p in data["pages"][total * k // n:total * (k + 1) // n]:
        title, w = p["title"], p["wikitext"]
        name = clean_title(title)
        if not title.startswith("Cookbook:") or "/" in title:
            skipped.append((title, "not a recipe page"))
            continue
        if re.search(r"(?i)\{\{\s*incomplete recipe", w):
            skipped.append((title, "marked incomplete by its editors"))
            continue
        if SOMEONE_ELSES.search(w) or SOMEONE_ELSES.search(name):
            skipped.append((title, "adapted from a commercial magazine, book, website or channel"))
            continue
        cats = [html.unescape(c).strip().replace("_", " ") for c in re.findall(r"(?i)\[\[\s*Category:([^\]|]+)", w)]
        low = [c.lower() for c in cats]
        if any(c in ("pet recipes", "turtle recipes", "duplicate recipes", "mixes", "ingredients") for c in low):
            skipped.append((title, "not a dish, or marked as a duplicate"))
            continue
        box, body = summary_params(w)
        boxcat = wiki_text(box.get("category", "")).strip()
        kinds = [c[12:] for c in cats if c.lower().startswith("recipes for ")]
        if SKIP_TITLE.search(name) or (SKIP_CAT.search(boxcat) and not any(KEEP_ANYWAY.search(k) for k in kinds)) or \
                (any(SKIP_FOR.match(k) for k in kinds) and not any(KEEP_ANYWAY.search(k) for k in kinds + [boxcat])):
            skipped.append((title, "a drink, sauce, spice mix or other component, not a meal"))
            continue

        secs = sections(body)
        intro = secs[0][2]
        lines, steps, notes = [], [], []
        mode, mode_level = None, 0
        for level, head, text in secs[1:]:
            if re.search(r"(?i)\b(equipments?|utensils|overview)\b", head):
                mode, mode_level = None, level
            elif ING_HEADS.match(head) and (mode != "steps" or not lines):
                mode, mode_level = "ing", level
            elif STEP_HEADS.match(head) and not (mode == "ing" and level > mode_level):
                mode, mode_level = "steps", level
            elif NOTE_HEADS.search(head) and not (mode in ("ing", "steps") and level > mode_level and re.search(r"sauce|cake|dough", head, re.I)):
                mode = "notes" if re.search(r"note|tip|warning", head, re.I) else None
                mode_level = level
            elif mode and level <= mode_level:
                mode = None
            if mode == "ing":
                part = head if not ING_HEADS.match(head) else ""
                for heads, cells in table_rows(text):
                    nm = cells[0]
                    if not nm or re.match(r"(?i)^(total|ingredients?)\b", nm):
                        continue
                    if HEADING.match(nm) and not re.search(r"\d", " ".join(cells)):
                        part = nm
                        continue
                    amt = {}
                    for h, c in zip(heads[1:], cells[1:]):
                        key = "weight" if "weight" in h else "volume" if "volume" in h else "count" if "count" in h else None
                        if key and re.search(r"\d|[½¼¾⅓⅔⅛]", c):
                            amt[key] = c
                    if not heads:
                        amt = {"volume": " ".join(cells[1:])}
                    best = amt.get("weight") if amt.get("weight") and re.search(r"\d\s*(g|kg|oz|lb)", amt["weight"]) else None
                    small = amt.get("volume") and re.search(r"t(ea|able)?sp|tablespoon|teaspoon|pinch", amt["volume"], re.I)
                    qty_text = (amt["volume"] if small else best) or amt.get("volume") or amt.get("count") or ""
                    if qty_text == amt.get("count"):
                        qty_text = re.sub(r"\bea\b\.?", "", qty_text)
                    lines.append((part, f"{qty_text} {nm}".strip()))
                plain = re.sub(r"(?s)\{\|.*?\n\|\}", " ", text)
                bullets = [m for m in (re.match(r"^\s*([*#:;]+)\s*(.*)$", l) for l in wiki_text(plain).splitlines()) if m and m.group(2).strip()]
                for k, m in enumerate(bullets):
                    t = m.group(2).strip()
                    # "* Filling" followed by indented bullets is a heading, not an ingredient
                    after = bullets[k + 1] if k + 1 < len(bullets) else None
                    nested = after and not re.search(r"\d|[½¼¾⅓⅔⅛]", t) and (
                        len(after.group(1)) > len(m.group(1)) or (HEADING.match(t) and re.match(r"[\d½¼¾⅓⅔⅛]", after.group(2))))
                    if t:
                        if nested or m.group(1).endswith(";") or (t.endswith(":") and not re.search(r"\d", t)):
                            part = t.strip(":")
                            continue
                        lines.append((part, t))
            elif mode == "steps":
                got = to_steps(text)
                if got and head and not STEP_HEADS.match(head):
                    got[0] = f"{head}: {got[0]}"
                steps += got
            elif mode == "notes":
                notes += to_steps(text)
        if not lines or not steps:
            skipped.append((title, "no ingredient list" if not lines else "no method"))
            continue

        intro_text = " ".join(l for l in wiki_text(re.sub(r"(?s)\{\|.*?\n\|\}", " ", intro)).splitlines()
                              if l.strip() and not l.strip().startswith(("|", "*", "#", ":")))
        intro_text = re.sub(r"\(\s*[;,]?\s*\)", "", re.sub(r"\s+", " ", intro_text)).strip(" |")
        intro_text = re.sub(r"\s+([,.;])", r"\1", intro_text)
        sentences = re.split(r"(?<=[.!?])\s+(?=[A-Z])", intro_text)
        desc = ""
        for s in sentences:
            if len(desc) + len(s) > 260:
                break
            desc = (desc + " " + s).strip()
        if len(desc) < 15 or "|" in desc:
            desc = ""

        found = []
        for c in low:
            key = re.sub(r"^(national )?(.*?) (recipes|cuisine|cuisines)$", r"\2", c).replace("-", " ").strip()
            if key in COUNTRY and key not in found:
                found.append(key)
        for m in re.findall(r"(?i)\[\[Cookbook:Cuisine of (?:the )?([^\]|]+)", w):
            key = PLACE.get(m.strip().lower())
            if key and key not in found:
                found.append(key)
        specific = [k for k in found if k not in BROAD] or found
        origin_key = specific[0] if specific else None
        cuisine = COUNTRY[origin_key] if origin_key else next((c for rx, c in TITLE_CUISINE if re.search(rx, name, re.I)), "International")
        origin = origin_of(origin_key) if origin_key else ""
        if not origin_key or name.lower() in BY_NAME:
            cuisine, origin = place_recipe(name, desc) or (cuisine, origin)

        hay = " ".join([boxcat] + [c for c in cats if not c.lower().startswith("recipes using")])
        meal = None
        dish = re.split(r"(?i)\b(?:with|in|topped|on)\b", name)[0]      # "Fish Topped with Salsa" isn't a salsa
        for text in (boxcat + " " + dish, boxcat + " " + name):
            for rx, mt in MEALS:
                if re.search(rx, text, re.I) and not (mt == ["dessert"] and NOT_DESSERT.search(name)) and not (mt == ["side", "snack"] and re.search(r"pudding|sandwich", name, re.I)):
                    meal = mt
                    break
            if meal:
                break
        if not meal or (meal == ["dinner", "lunch"] and re.search(r"Recipes for dessert|Dessert recipes", hay)):
            for rx, mt in MEALS:
                if re.search(rx, hay, re.I) and not (mt == ["dessert"] and NOT_DESSERT.search(name)):
                    meal = mt
                    break
        meal = meal or ["dinner", "lunch"]
        if "side dish recipes" in low and meal == ["dinner", "lunch"] and "main course recipes" not in low:
            meal = ["side"]

        # A few pages were contributed from elsewhere, and say so.
        credit = ""
        m = re.search(r"Originally posted to Foodista\]? by (?:user )?([^.\n\[]{2,40}?)\. ", w)
        if m:
            credit = f"{wiki_text(m.group(1)).strip()} (Foodista, CC BY), "
        elif "frosina.org" in w.lower():
            credit = "Frosina.org, "
        elif re.search(r"reuses material from the article \[\[w:", w):
            credit = "Wikipedia contributors, "
        desc = re.sub(r"\s*(?:Originally posted to Foodista|Foodista recipes are)[^.]*\.", "", desc).strip()

        parsed = []
        for part, t in lines:
            t = re.sub(r"\s+", " ", t).strip(" ,;")
            if not t or len(t) > 260:
                continue
            l = parse_line(t)
            l.update(size=None, role=None, part=part)
            parsed.append(l)
        steps = clean_steps(steps)
        for warn in notes:
            warn = re.sub(r"\s*(?:Please )?[Ss]ee the [^.]*\b(?:module|page|article)\b[^.]*\.?", "", warn).strip()
            if re.search(r"\b(contains? (?:raw|uncooked) eggs?|undercooked|toxic|poison\w*|burn (?:yourself|your|you)|catch fire)\b", warn, re.I) and len(warn) < 300:
                steps.append("Safety note: " + full_stop(british(warn)))
        prep, cook, wait, est = times_from(box, steps, len(parsed))
        srv = servings_from(box)
        d = re.match(r"\d", box.get("difficulty", ""))
        d = int(d.group(0)) if d else 2
        img = re.search(r"(?i)\[\[\s*(?:file|image)\s*:\s*([^\]|]+)", box.get("image", "")) or re.search(r"(?i)\[\[\s*(?:file|image)\s*:\s*([^\]|]+)", w)
        img = img.group(1) if img else (box.get("image", "") if re.fullmatch(r"(?i)[^\[\]{}|]+\.(jpe?g|png|webp)", box.get("image", "").strip()) else None)
        out.append({
            "srcId": name, "source": "wikibooks", "name": name, "description": desc, "origin": origin, "cuisineRaw": cuisine,
            "category": "soup" if meal == ["lunch", "dinner"] and re.search("soup|chowder", boxcat + name, re.I) else "salad" if "salad" in (boxcat + name).lower() else "",
            "mealTypes": meal, "servings": srv, "targetPerServing": None, "servingsEstimated": srv is None,
            "prepMins": prep, "cookMins": cook, "waitMins": wait, "timesEstimated": est,
            "difficulty": "easy" if d <= 2 else "medium" if d == 3 else "hard", "spice": None,
            "steps": steps, "toolText": " ".join(steps),
            "tags": [t for t in (boxcat.replace("recipes", "").replace("Recipes", "").replace("for ", "").strip().lower(),) if t and len(t) < 25],
            "lines": parsed, "ratio": "weight", "photo": None, "commonsFile": img.strip().replace("_", " ") if img else None,
            "source_info": {**SOURCE, "url": "https://en.wikibooks.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"), safe=":/()',"),
                            "author": credit + "Wikibooks contributors"},
            "srcGF": any("gluten-free" in c for c in low), "srcDiets": None,
        })
    return out, skipped


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    recs, skipped = load(sys.argv[1])
    print(f"{len(recs)} recipes, {len(skipped)} skipped:", collections.Counter(w for _, w in skipped).most_common())
    print("cuisines:", collections.Counter(r["cuisineRaw"] for r in recs).most_common())
    print("meals:", collections.Counter(r["mealTypes"][0] for r in recs).most_common())
    print("times given:", sum(not r["timesEstimated"] for r in recs), " servings given:", sum(not r["servingsEstimated"] for r in recs),
          " with a photo:", sum(bool(r["commonsFile"]) for r in recs))
