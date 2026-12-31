#!/usr/bin/env python3
"""Copy one extracted source line into a page as the claim quote.

Producers do not type quotes. The line is the full extractor line (HTML via tools/fetch.py
`html_to_text`, PDF via `pdftotext -layout`) of the bytes at
`$EVIDENCE_DIR/by-sha256/<sha256 registered for KEY>`. The quote is that line, unmodified.

  python3 tools/promote.py --page ID --field FIELD --source KEY --line N [--type-basis]
  python3 tools/promote.py --page ID --field type_basis --source KEY --line N --form-line M
  python3 tools/promote.py --page ID --field type_basis --source KEY --line N --title "Upright Vacuum" [--form-line M]
  python3 tools/promote.py lines --source KEY [--grep PATTERN]

--field is a claim path: `model_number`, `type_basis`, or `specs.motor_power_w`.
--type-basis writes the same line into `type_basis` as well (or instead of --field).
--form-line records a split type_basis: line N is the model-code line and the stored
quote, line M is the form-word line, and loc is `lines N and M`. A single --line is unchanged.
--title takes the type phrase from the maker's title, for a document whose body lists the
exact model code on line N. Add --form-line M when the title fits two types and line M
settles it. verify_quotes.py checks both.
`lines` prints `N<TAB>line` for every extracted line, or only lines matching PATTERN.
"""
import argparse, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sources
import verify_quotes
import evidence
import yaml


def _find_page(root, ident):
    hits = []
    for kind in ("models", "families"):
        base = os.path.join(root, "data", kind)
        if not os.path.isdir(base):
            continue
        for brand in os.listdir(base):
            path = os.path.join(base, brand, ident + ".yaml")
            if os.path.isfile(path):
                hits.append(path)
    if len(hits) != 1:
        raise SystemExit(f"promote: {ident} matched {hits or 'no page'}")
    return hits[0]


def _lines_for(root, key):
    reg = sources.load_sources(root, include_auto=True)
    entry = reg.get(key)
    if not isinstance(entry, dict):
        raise SystemExit(f"promote: source {key} is not registered")
    sha = entry.get("sha256")
    # promote copies a line from a source that is already registered. The same bytes
    # check gates that copy: a missing or mismatched file is refused when EVIDENCE_DIR is set.
    evidence.require_evidence(sha)
    data = verify_quotes.evidence_bytes(sha, {})
    if data is None:
        raise SystemExit(f"promote: bytes for source {key} not found (EVIDENCE_DIR/by-sha256/{sha})")
    return verify_quotes.extract_lines(data)


def _set_quote(doc, field, line, key, number, loc=None):
    parts = [p for p in field.split(".") if p]
    if not parts:
        raise SystemExit("promote: empty --field")
    node = doc
    for part in parts[:-1]:
        cur = node.get(part)
        if not isinstance(cur, dict):
            cur = {}
            node[part] = cur
        node = cur
    claim = node.get(parts[-1])
    if not isinstance(claim, dict):
        claim = {}
        node[parts[-1]] = claim
    claim["quote"] = line
    claim["src"] = key
    if loc is not None:
        claim["loc"] = loc
    elif not claim.get("loc"):
        claim["loc"] = f"line {number}"
    srcs = doc.get("sources")
    if isinstance(srcs, list) and key not in srcs:
        srcs.append(key)


def promote(page, field, key, number, also_type_basis, form_line=None, title=None):
    root = sources.ROOT
    lines = _lines_for(root, key)
    if number < 1 or number > len(lines):
        raise SystemExit(f"promote: line {number} is outside 1..{len(lines)} for {key}")
    line = lines[number - 1]
    path = _find_page(root, page)
    doc = yaml.safe_load(open(path, encoding="utf-8"))
    if not isinstance(doc, dict):
        raise SystemExit(f"promote: {path} is not a mapping")
    if form_line is not None:
        if form_line < 1 or form_line > len(lines):
            raise SystemExit(f"promote: form line {form_line} is outside 1..{len(lines)} for {key}")
        if form_line == number:
            raise SystemExit("promote: --form-line must be a different line from --line")
        if field and field != "type_basis":
            _set_quote(doc, field, line, key, number)
        _set_quote(doc, "type_basis", line, key, number,
                   loc=f"line {number}, title and line {form_line}" if title else f"lines {number} and {form_line}")
    elif title:
        if field and field != "type_basis":
            _set_quote(doc, field, line, key, number)
        _set_quote(doc, "type_basis", line, key, number, loc=f"line {number} and title")
    else:
        if field:
            _set_quote(doc, field, line, key, number)
        if also_type_basis or field in (None, "", "type_basis"):
            _set_quote(doc, "type_basis", line, key, number)
    if title:
        doc["type_basis"]["v"] = title
        doc["type_basis"].setdefault("conf", "high")
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(doc, f, sort_keys=False, allow_unicode=True, width=10**6)
    where = doc["type_basis"]["loc"] if title else f"lines {number} and {form_line}" if form_line is not None else f"line {number}"
    print(f"{page}\t{field or 'type_basis'}\t{key}\t{where}\t{len(line)} bytes")


def list_lines(key, pattern):
    import re
    rx = re.compile(pattern) if pattern else None
    root = sources.ROOT
    for n, line in enumerate(_lines_for(root, key), 1):
        if rx and not rx.search(line):
            continue
        print(f"{n}\t{line}")


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd")
    lines = sub.add_parser("lines", help="print numbered extractor lines for a source")
    lines.add_argument("--source", required=True)
    lines.add_argument("--grep", help="regular expression; only matching lines are printed")
    ap.add_argument("--page")
    ap.add_argument("--field")
    ap.add_argument("--source")
    ap.add_argument("--line", type=int)
    ap.add_argument("--form-line", type=int, help="form-word line for a split type_basis; --line is the model-code line")
    ap.add_argument("--title", help="type phrase printed in the maker's title; --line is the body line with the model code")
    ap.add_argument("--type-basis", action="store_true")
    args = ap.parse_args(argv)
    if args.cmd == "lines":
        list_lines(args.source, args.grep)
        return 0
    if not args.page or not args.source or not args.line or not (args.field or args.type_basis):
        ap.error("need --page, --source, --line, and --field or --type-basis")
    if args.form_line is not None and not (args.type_basis or args.field in (None, "", "type_basis")):
        ap.error("--form-line records a split type_basis; pass --field type_basis or --type-basis")
    if args.title and not (args.type_basis or args.field == "type_basis"):
        ap.error("--title records a type_basis; pass --field type_basis or --type-basis")
    promote(args.page, args.field, args.source, args.line, args.type_basis, args.form_line, args.title)
    return 0


if __name__ == "__main__":
    sys.exit(main())
