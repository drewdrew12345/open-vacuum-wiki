#!/usr/bin/env python3
"""Compile the history section at build time. DERIVED output only (reports/data-sot.md): edit data/history/{events,tech,
manufacturers,lineage}/*.yaml directly, never timeline.yaml. `--check` exits 1 when the committed timeline is stale.
Reads data/history/{events,tech,manufacturers,lineage}/*.yaml and writes
  data/history/timeline.yaml  (kind: timeline hub page, validated)
  site/out/history.html       (local static page; gitignored, never published)
"""
import os, sys, glob, html, yaml, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from srctext import ROOT

ERAS = [("pre-1900", "Before 1900: sweepers and hand pumps", 0, 1899), ("1900-1919", "1900-1919: powered suction and the upright", 1900, 1919),
        ("1920-1945", "1920-1945: canisters, direct sales, brands", 1920, 1945), ("1946-1979", "1946-1979: post-war appliances, HEPA, power nozzles", 1946, 1979),
        ("1980-1999", "1980-1999: handhelds, cyclones, consolidation", 1980, 1999), ("2000-present", "2000-present: robots, cordless, Chinese OEMs", 2000, None)]

def load(sub):
    return {d["id"]: d for d in (yaml.safe_load(open(p)) for p in sorted(glob.glob(os.path.join(ROOT, "data", "history", sub, "*.yaml"))))}

def era_of(y):
    for eid, _, a, b in ERAS:
        if y >= a and (b is None or y <= b): return eid

def chains(tech):
    """maximal predecessor->successor paths through the editorial tech graph."""
    out = []
    def go(path):
        nxt = tech[path[-1]].get("successors") or []
        if not nxt: out.append(path); return
        for n in nxt: go(path + [n])
    for t in tech.values():
        if not t.get("predecessors"): go([t["id"]])
    return out

def build(write=True):
    ev, tech, mf = load("events"), load("tech"), load("manufacturers")
    lin = [e for d in load("lineage").values() for e in d["edges"]]
    eras = []
    for eid, label, a, b in ERAS:
        ids = sorted([i for i, e in ev.items() if era_of(int(e["date"]["start"][:4])) == eid], key=lambda i: (ev[i]["date"]["start"], i))
        eras.append({"id": eid, "label": label, "start": a, "end": b, "events": ids})
    counts = {"events_by_type": dict(collections.Counter(e["type"] for e in ev.values())),
              "events_by_era": {e["id"]: len(e["events"]) for e in eras},
              "date_status": dict(collections.Counter(e["date_status"] for e in ev.values())),
              "tech_milestones": len(tech), "manufacturers": len(mf), "lineage_edges": len(lin),
              "lineage_edges_by_rel": dict(collections.Counter(e["rel"] for e in lin)),
              "pages_with_lineage": len({e["from"] for e in lin})}
    tl = {"kind": "timeline", "id": "vacuum-history", "title": "History of the vacuum cleaner",
          "generated_by": "tools/build_history.py", "eras": eras, "tech_chains": chains(tech), "counts": counts}
    if not write:
        return tl
    p = os.path.join(ROOT, "data", "history", "timeline.yaml")
    yaml.safe_dump(tl, open(p, "w"), sort_keys=False, allow_unicode=True, width=200)
    write_html(tl, ev, tech, mf)
    return tl

def write_html(tl, ev, tech, mf):
    import sources as source_registry
    REG = source_registry.load_sources(include_auto=False)
    e_ = html.escape
    def cite(c):
        s = REG.get(c["src"], {}); flag = " (pointer)" if s.get("source_type") == "encyclopedia_pointer" else ""
        return f'<li>“{e_(c["quote"])}” — <a href="{e_(s.get("url",""))}">{e_(s.get("title", c["src"]))}</a>{flag}, {e_(c.get("loc",""))} [{c.get("conf")}]</li>'
    h = ["<!doctype html><meta charset=utf-8><title>History of the vacuum cleaner</title>",
         "<style>body{font:15px/1.45 system-ui;max-width:60em;margin:2em auto}h3{margin-bottom:.2em}.d{color:#666}.disp{color:#a40}small li{color:#444}</style>",
         f"<h1>{e_(tl['title'])}</h1><p class=d>Compiled from data/history by tools/build_history.py. Every dated statement below shows its verbatim source quote.</p>"]
    for era in tl["eras"]:
        h.append(f"<h2>{e_(era['label'])}</h2>")
        for i in era["events"]:
            e = ev[i]; d = e["date"]; ds = d["start"] + (f"–{d['end']}" if d.get("end") else "")
            st = f' <span class=disp>[{e["date_status"]}]</span>' if e["date_status"] != "confirmed" else ""
            h.append(f"<h3 id={i}>{e_(ds)} · {e_(e['title'])}{st}</h3><p>{e_(e['description'])}</p><small><ul>")
            h += [cite(c) for c in e["date_claims"] + e.get("claims", [])]
            for dp in e.get("disputes") or []:
                h.append(f"<li class=disp>Dispute ({e_(dp['point'])}): {e_(dp.get('note',''))}</li>")
            h.append("</ul></small>")
    h.append("<h2>Technology chains (editorial grouping)</h2><ul>")
    h += ["<li>" + " → ".join(e_(tech[t]["technology"]) for t in c) + "</li>" for c in tl["tech_chains"]]
    h.append("</ul><h2>Manufacturers</h2><ul>")
    for m in sorted(mf.values(), key=lambda m: m["name"]):
        f = (m.get("founded") or {}).get("v", "unknown")
        h.append(f"<li><b>{e_(m['name'])}</b> — founded {e_(str(f))}; " + "; ".join(f"{r['rel'].replace('_',' ')} {e_(r['target'])} {e_(str(r.get('date') or ''))}" for r in m.get("relations", [])) + "</li>")
    h.append("</ul>")
    os.makedirs(os.path.join(ROOT, "site", "out"), exist_ok=True)
    open(os.path.join(ROOT, "site", "out", "history.html"), "w").write("\n".join(h))

def check():
    """Derived-file freshness (tools/check_sot.py): the committed timeline must equal a rebuild from data/history."""
    p = os.path.join(ROOT, "data", "history", "timeline.yaml")
    want = yaml.safe_dump(build(write=False), sort_keys=False, allow_unicode=True, width=200)
    have = open(p, encoding="utf-8").read() if os.path.exists(p) else ""
    return want == have

if __name__ == "__main__":
    if "--check" in sys.argv:
        ok = check(); print("timeline.yaml up to date" if ok else "timeline.yaml is stale: run python3 tools/build_history.py"); sys.exit(0 if ok else 1)
    tl = build(); print(yaml.safe_dump(tl["counts"], sort_keys=False)); print("chains:", len(tl["tech_chains"]))
