"""Download every page of the Wikibooks Cookbook's Category:Recipes (CC BY-SA 4.0)
as wikitext, through the public API, one request at a time.

    python -I fetch_wikibooks.py <output.json>
"""
import json, sys, time, urllib.parse, urllib.request
API = "https://en.wikibooks.org/w/api.php"
UA = "recipe-import-script/1.0"

def get(params):
    url = API + "?" + urllib.parse.urlencode({**params, "format": "json", "formatversion": 2, "maxlag": 5})
    for attempt in range(6):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": UA}), timeout=60) as r:
                d = json.loads(r.read().decode("utf-8"))
            if "error" not in d:
                return d
            err = d["error"].get("code")
        except Exception as e:
            err = repr(e)
        print("retry", attempt, err, flush=True)
        time.sleep(3 * (attempt + 1))
    raise SystemExit("gave up: " + url)

rights = get({"action": "query", "meta": "siteinfo", "siprop": "rightsinfo"})["query"]["rightsinfo"]
if "Attribution-Share Alike 4.0" not in rights["text"]:
    raise SystemExit(f"Unexpected licence: {rights}")
pages, cont, n = {}, {}, 0
while True:
    d = get({"action": "query", "generator": "categorymembers", "gcmtitle": "Category:Recipes", "gcmtype": "page",
             "gcmlimit": 50, "prop": "revisions", "rvprop": "content|ids|timestamp", "rvslots": "main", **cont})
    for p in d.get("query", {}).get("pages", []):
        rev = (p.get("revisions") or [None])[0]
        if rev:
            pages[p["pageid"]] = {"pageid": p["pageid"], "title": p["title"], "revid": rev["revid"],
                                  "timestamp": rev["timestamp"], "wikitext": rev["slots"]["main"]["content"]}
    n += 1
    if n % 20 == 0:
        print(n, "requests", len(pages), "pages", flush=True)
    if "continue" not in d:
        break
    cont = d["continue"]
json.dump({"licence": rights, "pages": sorted(pages.values(), key=lambda p: p["title"])},
          open(sys.argv[1], "w", encoding="utf-8"), ensure_ascii=False)
print("done", len(pages), "pages")
