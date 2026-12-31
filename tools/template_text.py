"""Template-text policy (fixes1, review H1/E1/E2).

Several generators (authoring/thin.py, kenmore.py, categories.py, p3/p4) used to attach generic, keyword-triggered
maintenance steps and troubleshooting fixes to pages ("Unplug.", "remove the full bag by its collar", "air-dry fully
(usually 24 h)"). Those words were not in the cited manual and were sometimes wrong for the machine (a robot told to
unplug). Policy:

* A generic maintenance template is replaced by a pointer to the manual section it was triggered by (heading + page).
  The pointer claims only what the reference quote shows: that the manual has a section with that heading.
* Troubleshooting causes keep the wiki's short wording, but a cause is dropped when its evidence quote does not state it
  (a bare topic word such as "battery" or a safety warning), thermal/overheat duplicates are merged, and fixes carry no
  invented steps ("Unplug", wait times).

clean_page() is applied by the generators and by tools/fixes1_migrate.py, so regenerated data matches the migration.
"""
import os, re
from srctext import ROOT, find

# exact step lists emitted by the old generic templates (any page whose steps equal one of these is templated)
TEMPLATE_STEPS = [
    # authoring/thin.py STEPS
    ["Unplug.", "Open the bag compartment and remove the full bag by its collar.", "Fit a genuine replacement bag fully onto the inlet and close the compartment."],
    ["Remove the dust cup.", "Empty it over a bin; wipe the screen.", "Refit until it clicks."],
    ["Remove the filter(s) as the manual shows.", "Rinse washable filters in plain water and air-dry fully (usually 24 h) or fit a new filter.", "Refit in the stated order."],
    ["Unplug and turn the nozzle over.", "Remove the bottom plate/cover, lift out the brushroll and old belt.", "Fit the new belt on the motor shaft and brushroll, refit."],
    ["Turn the robot over; release the brush cover.", "Lift out the main brush, cut away wrapped hair, clean the end caps.", "Refit and lock the cover."],
    ["Pull or unscrew the side brush.", "Remove hair, wipe, and refit (replace when bristles are bent)."],
    ["Unplug.", "Check hose, wand, nozzle and inlet in turn and remove the blockage with a blunt object."],
    # authoring/categories.py additions to thin.STEPS
    ["Switch off / unplug the unit.", "Release the canister or bag as the manual shows and empty or replace it.", "Check the filter and refit; make sure seals seat fully."],
    ["Park the machine at a drain; switch off and remove the key.", "Drain the recovery (dirty) tank, then any remaining solution.", "Rinse tanks, clean the float/filter screens, leave lids open to dry."],
    ["Raise and remove the squeegee.", "Rinse the blades; rotate or replace worn edges.", "Refit and check the height/angle per the manual."],
    ["Unplug / switch off.", "Fill with the water (and only the detergent) the manual specifies, to the marked level.", "Refit the tank and cap."],
    # authoring/kenmore.py MAINT
    ["Switch off and unplug.", "Open the bag compartment and lift the full bag out by its cardboard collar.", "Slide the new bag's collar fully into the holder, tuck the bag in and close the lid without pinching it."],
    ["Switch off and unplug.", "Release the dust cup, hold it over a bin and open the bottom/lid to empty.", "Close and refit until it clicks."],
    ["Open the bag compartment and remove the bag.", "Lift out the motor safety filter, tap or rinse it as the manual directs (dry fully) or replace it.", "Refit filter and bag."],
    ["Open the exhaust filter cover.", "Swap the filter.", "Close the cover until it latches."],
    ["Unplug. Remove the nozzle cover screws/latches.", "Lift out the brushroll, slip the old belt off the motor shaft and brushroll.", "Fit the new belt, cut away hair/string, refit the brushroll and cover."],
    ["Unplug.", "Check the hose, wand, nozzle neck and bag/cup inlet in turn; push a blunt object through, never a sharp one."],
]
_TS = {tuple(s) for s in TEMPLATE_STEPS}

POINTER_RX = re.compile(r"^The manual's “.+” section \(p\.\d+\) gives the steps")

def heading_label(h):
    h = re.sub(r"\s+", " ", h).strip().rstrip(":.")
    if h.isupper() or h == h.title():  # "BELT REPLACEMENT" / "Changing The Filter Bag" -> "Belt replacement"
        h = h[:1].upper() + h[1:].lower()
    return h

def pointer_step(heading, loc):
    return f"The manual's “{heading_label(heading)}” section ({loc}) gives the steps and figures; they are not reproduced here."

def is_template(m):
    return tuple(m.get("steps") or []) in _TS

def clean_maintenance(m, typ):
    if not is_template(m) or not m.get("refs"): return m
    r = m["refs"][0]
    m = dict(m)
    m["steps"] = [pointer_step(r["quote"], r["loc"])]
    if typ == "robot" and re.search(r"bag", m["task"], re.I):
        m["task"] = heading_label(r["quote"])  # robots: say what the manual's heading says (a base/dock bag), not a cleaner-bag task
    return m

THERMAL = {"Overheat protection tripped", "Thermal protector tripped (overheat from a blockage or dirty filter)",
           "Thermal protector tripped (blocked airflow / dirty filter)"}
# cause -> regex its evidence quote must match, else the cause is dropped (the quote only named a topic)
NEEDS = {"Battery flat or not seated": r"\blow\b|flat|not charged|recharg|charge the|discharg|dead|not (?:inserted|seated|installed|fitted|properly)",
         "Dirty charging contacts": r"clean|dirt|dust|wipe",
         "Dirty cliff sensors": r"clean|dirt|dust|wipe",
         "Robot trapped on an obstacle": r"stuck",
         **{t: r"protector|overheat|thermal|cut.?out" for t in THERMAL}}
NOT = {t: r"inadvertent|external switching" for t in THERMAL}  # the standard safety warning is not a troubleshooting cause
FIX = {"Unplug, clear hair and debris from the brushroll, then check the belt.": "Clear hair and debris from the brushroll, then check the belt.",
       "Unplug, clear hair and debris from the brushroll.": "Clear hair and debris from the brushroll.",
       "Unplug, clear the brushroll and end caps, restart.": "Clear the jam from the brushroll and end caps, then restart."}

def clean_issue(iss):
    causes, refs = iss.get("causes") or [], iss.get("refs") or []
    if len(causes) != len(refs):  # hand-written issue (refs not one-per-cause): only rewrite fixes
        return dict(iss, causes=[dict(c, fix=FIX.get(c["fix"], c["fix"])) for c in causes])
    out = []
    for c, r in zip(causes, refs):
        q = r.get("quote", "")
        rx = NEEDS.get(c["cause"])
        if rx and not re.search(rx, q, re.I): continue
        if c["cause"] in NOT and re.search(NOT[c["cause"]], q, re.I): continue
        if c["cause"] in THERMAL and len(q.split()) < 3: continue  # a bare "THERMAL" heading states no cause
        c = dict(c, fix=FIX.get(c["fix"], c["fix"]))
        if c["cause"] in THERMAL:
            c = {"cause": "Thermal (overheat) protector tripped",
                 "fix": f"Let it cool, then restart as the manual describes ({r['loc']})." if re.search(r"cool", q, re.I) else f"Reset it as the manual describes ({r['loc']})."}
            prev = [k for k, o in enumerate(out) if o[0]["cause"] == c["cause"]]
            if prev:  # thermal/overheat duplicate pair: keep the fuller quote
                if len(q) > len(out[prev[0]][1].get("quote", "")): out[prev[0]] = (c, r)
                continue
        if any(o[0]["cause"] == c["cause"] for o in out): continue
        out.append((c, r))
    if not out: return None
    return dict(iss, causes=[c for c, _ in out], refs=[r for _, r in out])

# ---- durations: every "24 h" in our wording must be in a reference quote from the same manual, else it is dropped
def raw_pages(sid):
    p = os.path.join(ROOT, "cache", "txt", sid + ".txt")
    return [re.sub(r"\s+", " ", x) for x in open(p, errors="replace").read().split("\f")] if os.path.exists(p) else []

def support(sid, rx):
    """shortest verbatim fragment matching rx in the source, as a ref (or None)."""
    for i, t in enumerate(raw_pages(sid)):
        for m in re.finditer(rx, t, re.I):
            q = m.group(0).strip()
            if (i + 1) in (find(sid, q) or []): return {"src": sid, "loc": f"p.{i+1}", "quote": q}
    return None

DUR = re.compile(r"\(?(?:usually |at least |up to )?24 ?h(?:ours)?\b(?: \(up to 48 h\))?\)?", re.I)
SUP = r"(?:dry|air-dry|air dry)\b[^.]{0,40}?\b24 hours"
def back_durations(entry, texts_key, log, where):
    """entry: maintenance or issue dict; texts are steps or fixes. Each '24 h' must be in a ref quote."""
    refs = entry.get("refs") or []
    if any(re.search(r"\b24\b", r.get("quote", "")) for r in refs): return
    def has(): return any(DUR.search(s) for s in texts())
    def texts(): return entry["steps"] if texts_key == "steps" else [c["fix"] for c in entry["causes"]]
    if not has(): return
    sid = refs[0]["src"] if refs else None
    r = support(sid, SUP) if sid else None
    if r:
        entry["refs"] = refs + [r]; (log is not None) and log.append(f"{where}: 24 h backed by {r['loc']} {r['quote']!r}")
        return
    if texts_key == "steps": entry["steps"] = [re.sub(r"\s+", " ", DUR.sub("", s)).replace(" .", ".").replace(" ,", ",") for s in entry["steps"]]
    else:
        for c in entry["causes"]: c["fix"] = re.sub(r"\s+", " ", DUR.sub("", c["fix"])).replace(" .", ".")
    (log is not None) and log.append(f"{where}: unsourced 24 h dropped")

def clean_page(d, log=None, where=""):
    typ = d.get("type")
    if d.get("maintenance"):
        d["maintenance"] = [clean_maintenance(m, typ) for m in d["maintenance"]]
    if d.get("issues"):
        d["issues"] = [x for x in (clean_issue(i) for i in d["issues"]) if x]
    for m in d.get("maintenance") or []: back_durations(m, "steps", log, where)
    for i in d.get("issues") or []: back_durations(i, "fixes", log, where)
    return d
