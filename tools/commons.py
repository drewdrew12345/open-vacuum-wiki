#!/usr/bin/env python3
"""Wikimedia Commons candidate harvest for wiki brands (read-only public API, 1 request/s, descriptive UA).

  python3 tools/commons.py harvest     # -> cache/commons/files.json (title -> imageinfo + extmetadata + categories)

Only metadata is fetched here. tools/commons_match.py decides which files clearly depict a wiki model/brand,
and only files under CC0 / public domain / CC BY / CC BY-SA are ever downloaded.
"""
import os, sys, json, time, urllib.request, urllib.parse
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "cache", "commons")
API = "https://commons.wikimedia.org/w/api.php"
UA = "VacuumWikiBot/0.1 (+https://github.com/drewdrew12345/open-vacuum-wiki; reference wiki; image licence lookup) python-urllib"
_last = [0.0]

def api(**p):
    p.update(format="json", formatversion="2")
    wait = 1.0 - (time.time() - _last[0])
    if wait > 0: time.sleep(wait)
    req = urllib.request.Request(API + "?" + urllib.parse.urlencode(p), headers={"User-Agent": UA})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                _last[0] = time.time(); return json.load(r)
        except urllib.error.HTTPError as e:
            _last[0] = time.time()
            if e.code in (429, 503): time.sleep(30 * (attempt + 1)); continue
            raise
    raise RuntimeError("Commons API kept refusing; stopped")

SEEDS = {  # wiki brand -> Commons categories (walked 2 levels) and search phrases
 "blackanddecker": (["Black & Decker vacuum cleaners"], ["Black Decker vacuum", "Dustbuster"]),
 "bosch": (["Bosch vacuum cleaners"], ["Bosch vacuum cleaner"]),
 "dirtdevil": (["Dirt Devil"], ["Dirt Devil vacuum"]),
 "dyson": (["Dyson vacuum cleaners"], ["Dyson vacuum", "Dyson DC", "Dyson V"]),
 "electrolux": (["Electrolux vacuum cleaners"], ["Electrolux vacuum cleaner"]),
 "numatic": (["Numatic", "Henry (Numatic)"], ["Numatic Henry", "Henry vacuum"]),
 "hoover": (["Hoover vacuum cleaners"], ["Hoover vacuum cleaner", "Hoover upright"]),
 "kirby": (["Kirby Company"], ["Kirby vacuum"]),
 "karcher": (["Kärcher vacuum cleaners"], ["Kärcher vacuum", "Karcher WD", "Kärcher WD"]),
 "lg": (["LG vacuum cleaners"], ["LG CordZero", "LG vacuum"]),
 "miele": (["Miele vacuum cleaners"], ["Miele vacuum"]),
 "nilfisk": (["Nilfisk vacuum cleaners"], ["Nilfisk vacuum"]),
 "oreck": (["Oreck Corporation"], ["Oreck vacuum"]),
 "panasonic": (["Panasonic vacuum cleaners"], ["Panasonic vacuum cleaner"]),
 "samsung": (["Samsung vacuum cleaners"], ["Samsung vacuum", "Samsung Jet"]),
 "sebo": (["SEBO vacuum cleaners"], ["SEBO vacuum"]),
 "vorwerk": (["Vorwerk KG vacuum cleaners"], ["Vorwerk Kobold"]),
 "rowenta": (["Rowenta vacuum cleaners"], ["Rowenta vacuum"]),
 "irobot": (["Roomba", "IRobot Roomba"], ["Roomba", "iRobot Braava"]),
 "roborock": ([], ["Roborock"]),
 "ecovacs": ([], ["Ecovacs Deebot"]),
 "xiaomi": ([], ["Xiaomi robot vacuum", "Mi Robot Vacuum"]),
 "dreame": ([], ["Dreame vacuum"]),
 "eufy": ([], ["Eufy RoboVac"]),
 "shark": ([], ["Shark Navigator", "Shark vacuum", "Shark Rotator"]),
 "bissell": ([], ["Bissell vacuum", "Bissell carpet sweeper", "Bissell cleaner"]),
 "eureka": ([], ["Eureka vacuum"]),
 "kenmore": ([], ["Kenmore vacuum"]),
 "rainbow": ([], ["Rainbow vacuum Rexair", "Rainbow vacuum cleaner"]),
 "shopvac": ([], ["Shop-Vac"]),
 "ridgid": ([], ["Ridgid wet dry vac"]),
 "milwaukee": ([], ["Milwaukee vacuum M18"]),
 "dewalt": ([], ["DeWalt vacuum"]),
 "riccar": ([], ["Riccar vacuum"]),
 "tennant": ([], ["Tennant scrubber", "Tennant floor"]),
 "nutone": ([], ["NuTone central vacuum"]),
 "vacuflo": ([], ["Vacuflo"]),
 "lindhaus": ([], ["Lindhaus"]),
 "rugdoctor": ([], ["Rug Doctor"]),
 "minuteman": ([], ["Minuteman scrubber"]),
 "narwal": ([], ["Narwal robot"]),
 "midea": ([], ["Midea vacuum"]),
 "dupray": ([], ["Dupray steam"]),
 "host": ([], ["HOST dry carpet cleaning"]),
}

def cat_files(cat, depth=2, seen=None):
    seen = seen if seen is not None else set()
    if cat in seen: return []
    seen.add(cat); files = []
    cont = {}
    while True:
        j = api(action="query", list="categorymembers", cmtitle="Category:" + cat, cmlimit="500", cmtype="file|subcat", **cont)
        for m in j["query"]["categorymembers"]:
            if m["ns"] == 6: files.append(m["title"])
            elif m["ns"] == 14 and depth > 0: files += cat_files(m["title"][9:], depth - 1, seen)
        if "continue" not in j: break
        cont = {"cmcontinue": j["continue"]["cmcontinue"]}
    return files

def search_files(q, n=100):
    j = api(action="query", list="search", srsearch=q, srnamespace="6", srlimit=str(n))
    if "query" not in j:
        print("  search error", q, j.get("error", {}).get("code"), flush=True); return []
    return [x["title"] for x in j["query"]["search"]]

def info(titles):
    out = {}
    for i in range(0, len(titles), 40):
        j = api(action="query", titles="|".join(titles[i:i + 40]), prop="imageinfo|categories", iiprop="url|size|mime|extmetadata|sha1",
                iiurlwidth="480", iiextmetadatafilter="LicenseShortName|License|LicenseUrl|Artist|Credit|ImageDescription|ObjectName|UsageTerms|AttributionRequired|Copyrighted|Restrictions|DateTimeOriginal",
                cllimit="max", clshow="!hidden")
        for p in j["query"].get("pages", []):
            if p.get("missing") or not p.get("imageinfo"): continue
            out[p["title"]] = {"ii": p["imageinfo"][0], "cats": [c["title"] for c in p.get("categories") or []]}
    return out

def harvest():
    os.makedirs(OUT, exist_ok=True)
    fp = os.path.join(OUT, "files.json")
    db = json.load(open(fp)) if os.path.exists(fp) else {}
    hits = json.load(open(os.path.join(OUT, "hits.json"))) if os.path.exists(os.path.join(OUT, "hits.json")) else {}
    for brand, (cats, qs) in SEEDS.items():
        if brand in hits: continue
        titles = []
        for c in cats: titles += cat_files(c)
        for q in qs: titles += search_files(q)
        titles = [t for t in dict.fromkeys(titles) if t.lower().rsplit(".", 1)[-1] in ("jpg", "jpeg", "png", "webp")]
        need = [t for t in titles if t not in db]
        db.update(info(need))
        hits[brand] = titles
        json.dump(db, open(fp, "w")); json.dump(hits, open(os.path.join(OUT, "hits.json"), "w"), indent=0)
        print(f"{brand}: {len(titles)} files", flush=True)
    print(f"total files with metadata: {len(db)}")

if __name__ == "__main__":
    if sys.argv[1:] == ["harvest"]: harvest()
    else: print(__doc__)
