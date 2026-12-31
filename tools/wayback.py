#!/usr/bin/env python3
"""Look up an existing Wayback Machine snapshot for each manual-type source (reports/copyright.md rec. 7).

Read-only: uses the public availability API (https://archive.org/wayback/available?url=...), one request
every 2 s, honest User-Agent. Nothing is submitted to archive.org (no "Save Page Now").
Writes data/source-archives.yaml: <source id> -> {archive_url, snapshot, checked}. Sources with no snapshot
are recorded with archive_url: null so they are not re-queried until --recheck.
"""
import os, sys, json, time, datetime, urllib.request, urllib.error, urllib.parse, yaml
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
UA = "VacuumWikiBot/0.1 (reference wiki; Wayback availability lookup; 1 request / 2 s)"
TYPES = {"oem_manual", "oem_spec_sheet", "oem_parts_list", "oem_era_retailer_manual"}
OUT = os.path.join(ROOT, "data", "source-archives.yaml")

def lookup(url):
    q = "https://archive.org/wayback/available?" + urllib.parse.urlencode({"url": url})
    req = urllib.request.Request(q, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=40) as r:
        j = json.load(r)
    c = (j.get("archived_snapshots") or {}).get("closest") or {}
    if c.get("available") and str(c.get("status", "200")).startswith("2"):
        return c["url"].replace("http://", "https://", 1), c.get("timestamp")
    return None, None

def main():
    recheck = "--recheck" in sys.argv
    if recheck:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); import sot; sot.require_flag("wayback.py --recheck")  # default run only adds sources not yet looked up
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import sources as source_registry
    reg = source_registry.load_sources(include_auto=False)
    out = (yaml.safe_load(open(OUT)) if os.path.exists(OUT) else None) or {}
    todo = [s for s, v in reg.items() if v.get("source_type") in TYPES and (recheck or s not in out)]
    print(f"{len(todo)} sources to check", flush=True)
    fails = 0
    for i, sid in enumerate(todo, 1):
        try:
            au, ts = lookup(reg[sid]["url"]); fails = 0
        except urllib.error.HTTPError as e:
            fails += 1
            print(f"  {sid}: HTTP {e.code}", flush=True)
            if fails >= 3: print("3 errors in a row: stopping (rerun later; progress is saved)"); break
            ra = e.headers.get("Retry-After")
            time.sleep(int(ra) if ra and ra.isdigit() else 120 * fails); continue
        except Exception as e:
            print(f"  {sid}: error {e}", flush=True); fails += 1
            if fails >= 3: print("3 errors in a row, stopping"); break
            time.sleep(30); continue
        out[sid] = {"archive_url": au, "snapshot": ts, "checked": datetime.date.today().isoformat()}
        if i % 10 == 0:
            yaml.safe_dump(out, open(OUT, "w"), sort_keys=True, width=200); print(f"  {i}/{len(todo)}", flush=True)
        time.sleep(2)
    yaml.safe_dump(out, open(OUT, "w"), sort_keys=True, width=200)
    print(f"snapshots found: {sum(1 for v in out.values() if v.get('archive_url'))}/{len(out)}")

if __name__ == "__main__":
    main()
