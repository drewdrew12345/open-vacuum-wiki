"""Reviewed common ratings in a manufacturer's multi-model PDF. No general table inference."""
import functools
import re
from pathlib import Path

import yaml


@functools.lru_cache(maxsize=1)
def checked():
    entries = {}
    for table in yaml.safe_load(Path(__file__).with_name("shared-ratings.yaml").read_text(encoding="utf-8")):
        for page, line in table["pages"].items():
            key = (page, table["source"])
            if key in entries or not table["why"].strip():
                raise ValueError(f"duplicate or unexplained rating review for {key}")
            entries[key] = (table, line)
    return entries


# Each pattern describes the entire line, including any text from an adjacent
# wiring diagram. Do not split a line into values or interpret a column by position.
_ROWS = {
    "cord_length_ft": ("ft", r"Cord length (\d+) feet"),
    "bag_capacity": ("gal", r"Filter bag capacity (\d+\.\d+) gal\.(?: M| Reed contact swivel switch)?"),
    "weight_lb": ("lb", r"Body weight (\d+\.\d+) lbs Filter housing"),
    "sound_dba": ("dBA", r"Sound level (\d+) dBA(?: Hall sensor| Technical details may be subject to change\.)?"),
    "airflow_cfm": ("CFM", r"Airflow \(at motor\) (\d+\.\d+) CFM (?:Main switch in handle|Tube de manche|Logement sac poussiére)"),
    "water_lift_in": ("in", r"Water lift \(at motor\) (\d+(?:\.\d+)?) (?:inches (?:M|Interupteur principal)|in\. H2O)"),
    "motor_power_w": ("W", r"Power : (\d+) W"),
    "runtime_min": ("min", r"Running time max\. power: (\d+) min\."),
}


def _identity(doc, line):
    article = str((doc.get("model_number") or {}).get("v") or "")
    name = doc.get("name") or ""
    if doc.get("brand") == "sebo" and name.startswith("SEBO ") and re.fullmatch(r"\d{4,5}(?:AM|FC)", article):
        # Require the colour delimiter, so X7 Premium cannot prove X7.
        return line.casefold().startswith(f"#{article} {name[5:]} - ".casefold())
    if doc.get("brand") == "beko":
        return bool(article and line == article and name == "Beko " + article)
    return False


def _headings(lines, start):
    # Exclude contents entries ending in a page number and SEBO's disclaimer.
    pattern = r"(?i)\b(?:technical (?:details(?! may be subject)|data|specifications)|specifications(?! made by)|ratings)\b"
    for number, text in enumerate(lines, 1):
        if number < start and re.fullmatch(r"(?i)(?:2\.2 )?Technical (?:data|details)[. ]+\d+", " ".join(text.split())):
            continue
        for _ in re.finditer(pattern, text):
            yield number


def supports(doc, field, claim, source, lines):
    """Called on lines extracted from the hash-verified PDF by verify_quotes."""
    match = checked().get((doc.get("id"), claim.get("src")))
    if not match or doc.get("kind") != "model" or source.get("source_type") != "oem_manual":
        return False
    table, identity = match
    if table["sha256"] != source.get("sha256") or table["source"] not in doc.get("sources", []):
        return False
    loc = re.fullmatch(r"line ([1-9]\d*)", str(claim.get("loc")))
    if not loc or not field.startswith("specs.") or field[6:] not in _ROWS:
        return False
    number = int(loc[1])
    start, end = table["start"], table["end"]
    if not (1 <= identity <= len(lines) and 1 <= start < number <= end <= len(lines)):
        return False
    if number not in table["rows"] or lines[number - 1] != claim.get("quote"):
        return False
    if not _identity(doc, " ".join(lines[identity - 1].split())):
        return False
    if " ".join(lines[start - 1].split()) != table["heading"] or list(_headings(lines, start)) != [start]:
        return False
    if field == "specs.runtime_min" and claim.get("note") != "At maximum power.":
        return False
    unit, pattern = _ROWS[field[6:]]
    row = re.fullmatch(pattern, " ".join(claim["quote"].split()))
    return bool(row and claim.get("unit") == unit and str(claim.get("v")) == row[1])
