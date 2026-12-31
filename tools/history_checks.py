"""History-section integrity checks used by validate.py (ids, symmetry, pointer rules, disputes)."""
import collections
from srctext import norm

def run(docs, REG, results_by_file):
    """docs: [(path, doc)]. Appends errors/warnings into results_by_file[path]; returns summary dict."""
    by = collections.defaultdict(dict)
    for p, d in docs: by[d.get("kind")][d.get("id")] = (p, d)
    ev, mf, tech = by["history_event"], by["manufacturer"], by["tech_milestone"]
    pages_ids = set(by["model"]) | set(by["family"])
    def err(p, m): results_by_file[p]["schema_errors"].append(m)
    def warn(p, m): results_by_file[p].setdefault("warnings", []).append(m)
    def ptr(c): return REG.get(c.get("src"), {}).get("source_type") == "encyclopedia_pointer"
    pointer_only = []
    for i, (p, e) in ev.items():
        for m in e.get("manufacturers", []):
            if m not in mf: err(p, f"manufacturers: unknown manufacturer {m}")
        for t in e.get("tech", []):
            if t not in tech: err(p, f"tech: unknown tech_milestone {t}")
        allc = e["date_claims"] + e.get("claims", [])
        for c in allc:
            if ptr(c) and c.get("conf") == "high": err(p, f"encyclopedia_pointer claim at conf high ({c['src']})")
        if all(ptr(c) for c in allc): pointer_only.append(i)
        if e["date_status"] == "disputed":
            vals = {str(c["v"]) for c in e["date_claims"]} | {str(c["v"]) for dp in e.get("disputes", []) for c in dp["claims"]}
            if len(vals) < 2: err(p, "date_status disputed but fewer than two differing date values cited")
            if not e.get("disputes"): err(p, "date_status disputed but no disputes[] entry")
            srcs = {c["src"] for c in e["date_claims"]}
            if len(srcs) < 2: warn(p, f"disputed date relies on a single source ({srcs.pop()}): internal inconsistency")
        y = e["date"]["start"][:4]
        yv = [y] + ([y[:3] + "0s"] if e["date"].get("precision") == "decade" else [])  # "late 1940s" supports a decade-precision date
        if not any(v in str(c["v"]) or v in norm(c["quote"]) for c in e["date_claims"] for v in yv):
            warn(p, f"date start {y} not visible in any date_claim value/quote")
    for i, (p, m) in mf.items():
        for r in m.get("relations", []):
            if r["target"] not in mf: err(p, f"relations: unknown target {r['target']}")
            if r.get("event") and r["event"] not in ev: err(p, f"relations: unknown event {r['event']}")
        for k in m.get("key_dates", []):
            if k["event"] not in ev: err(p, f"key_dates: unknown event {k['event']}")
        if m.get("founded") is None and not m.get("gaps"): err(p, "founded is null but no gaps[] explanation")
        for f in ("founded", "hq", "founders"):
            c = m.get(f)
            if c and ptr(c) and c.get("conf") == "high": err(p, f"{f}: encyclopedia_pointer claim at conf high")
    for i, (p, t) in tech.items():
        fk = t["first_known"]["event"]
        if fk not in ev: err(p, f"first_known.event unknown {fk}")
        else:
            if i not in ev[fk][1].get("tech", []) and fk not in t.get("events", []): err(p, "first_known event not linked to this tech")
            starts = [ev[x][1]["date"]["start"] for x in t.get("events", []) if x in ev]
            if starts and min(starts) < ev[fk][1]["date"]["start"]: err(p, f"an event in events[] predates first_known ({min(starts)})")
        for x in t.get("events", []) + [v["event"] for v in t.get("evolution", [])]:
            if x not in ev: err(p, f"unknown event {x}")
        for q in t.get("predecessors", []):
            if q not in tech: err(p, f"unknown predecessor {q}")
            elif i not in tech[q][1].get("successors", []): err(p, f"asymmetric edge: {q} does not list {i} as successor")
        for q in t.get("successors", []):
            if q not in tech: err(p, f"unknown successor {q}")
            elif i not in tech[q][1].get("predecessors", []): err(p, f"asymmetric edge: {q} does not list {i} as predecessor")
    nlin = 0; rel_ok = {"design_lineage": tech, "made_by": mf, "brand_of": mf, "licensed_by": mf}
    for i, (p, s) in by["lineage_set"].items():
        for k, e in enumerate(s["edges"]):
            nlin += 1
            if e["from"] not in pages_ids: err(p, f"edges[{k}].from unknown model/family {e['from']}")
            if e["to"] not in rel_ok[e["rel"]]: err(p, f"edges[{k}].to {e['to']} is not a valid target for {e['rel']}")
    for i, (p, t) in by["timeline"].items():
        seen = [x for era in t["eras"] for x in era["events"]]
        for x in seen:
            if x not in ev: err(p, f"timeline: unknown event {x}")
        missing = set(ev) - set(seen)
        if missing: err(p, f"timeline missing {len(missing)} events (rebuild with tools/build_history.py)")
        for era in t["eras"]:
            for x in era["events"]:
                if x in ev:
                    y = int(ev[x][1]["date"]["start"][:4])
                    if y < era["start"] or (era["end"] is not None and y > era["end"]): err(p, f"{x} ({y}) outside era {era['id']}")
        for ch in t.get("tech_chains", []):
            for x in ch:
                if x not in tech: err(p, f"tech_chains: unknown {x}")
    tl = next(iter(by["timeline"].values()), (None, {}))[1]
    return {"events": len(ev), "by_type": collections.Counter(e["type"] for _, e in ev.values()),
            "by_era": {era["id"]: len(era["events"]) for era in tl.get("eras", [])},
            "date_status": collections.Counter(e["date_status"] for _, e in ev.values()),
            "manufacturers": len(mf), "tech": len(tech), "lineage_edges": nlin, "pointer_only": pointer_only}
