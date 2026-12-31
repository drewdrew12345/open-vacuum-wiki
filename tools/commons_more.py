#!/usr/bin/env python3
"""Second Commons harvest (images track): history / museum / patent categories and searches that tools/commons.py
did not cover. Read-only public API, 1 request/s, same UA. Writes cache/commons/more.json (title -> imageinfo + cats)
and cache/commons/more_hits.json (seed -> titles). Downloading still only happens for CC0/PD/CC BY/CC BY-SA files.

  python3 tools/commons_more.py harvest
"""
import os, sys, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import commons as C
SEEDS = {
 "history": (["Mechanical vacuum cleaners", "Vacuum cleaners of the United States", "Stark's Vacuum Museum", "Hubert Cecil Booth",
              "Puffing Billy (vacuum cleaner)", "Carpet sweepers", "Vacuum cleaners in museums", "Historical vacuum cleaners",
              "Vacuum cleaner advertisements", "Vintage vacuum cleaners", "Electrolux Model V", "Hoover Constellation"],
             ["Hoover Model O", "Spangler vacuum", "Booth vacuum cleaner 1901", "antique vacuum cleaner", "vintage vacuum cleaner", "1920s vacuum cleaner",
              "1930s vacuum cleaner", "1950s vacuum cleaner", "Electrolux XXX", "Kirby vacuum cleaner", "Hoover Junior", "Hoover Dustette",
              "Lux vacuum cleaner", "Kobold vacuum", "Trilobite Electrolux", "Dyson DC01", "G-Force vacuum", "carpet sweeper Bissell",
              "Filter Queen", "Royal vacuum cleaner", "Air-Way Sanitizor", "Rexair Rainbow", "Constellation vacuum"]),
 "patents": (["Vacuum cleaner patents", "Patent drawings of vacuum cleaners", "Carpet sweeper patents"],
             ["vacuum cleaner patent drawing", "carpet sweeper patent", "US patent vacuum cleaner", "Spangler patent 889823", "Kenney vacuum patent",
              "Booth patent suction", "cyclone separator patent"]),
 "types": (["Central vacuum cleaners", "Wet/dry vacuum cleaners", "Robotic vacuum cleaners", "Cordless vacuum cleaners", "Handheld vacuum cleaners",
            "Canister vacuum cleaners", "Upright vacuum cleaners", "Backpack vacuum cleaners", "Industrial vacuum cleaners", "Carpet cleaning machines",
            "Steam cleaners", "Floor scrubbers"], ["shop vac wet dry", "central vacuum inlet", "backpack vacuum", "upright vacuum cleaner", "canister vacuum cleaner",
            "robot vacuum cleaner", "stick vacuum cleaner", "vacuum cleaner bag", "vacuum cleaner HEPA filter", "vacuum cleaner beater bar brush roll"]),
}
def harvest():
    os.makedirs(C.OUT, exist_ok=True)
    fp = os.path.join(C.OUT, "more.json"); hp = os.path.join(C.OUT, "more_hits.json")
    db = json.load(open(fp)) if os.path.exists(fp) else {}; hits = json.load(open(hp)) if os.path.exists(hp) else {}
    for k, (cats, qs) in SEEDS.items():
        if k in hits: continue
        titles = []
        for c in cats:
            try: titles += C.cat_files(c, depth=1)
            except Exception as e: print("cat err", c, e, flush=True)
        for q in qs: titles += C.search_files(q, 60)
        titles = [t for t in dict.fromkeys(titles) if t.lower().rsplit(".", 1)[-1] in ("jpg", "jpeg", "png", "webp", "tif", "tiff", "gif")]
        db.update(C.info([t for t in titles if t not in db])); hits[k] = titles
        json.dump(db, open(fp, "w")); json.dump(hits, open(hp, "w"), indent=0)
        print(k, len(titles), flush=True)
if __name__ == "__main__":
    if sys.argv[1:] == ["harvest"]: harvest()
    else: print(__doc__)
