#!/usr/bin/env python3
"""Single-source-of-truth check (reports/data-sot.md). Runs in CI (.github/workflows/build-site.yml); needs no cache.

Fails when:
  1. a script outside authoring/archive/ and tools/archive/ looks like it writes under data/ (a write call plus a data/
     path) and is neither guarded (tools/sot.py guard()/require_flag()) nor declared below as a derived-file builder,
     an additive registrar, or a tool that reads data/ and writes elsewhere;
  2. an archived script lacks the guard header (`_sot.guard(__file__)`, or the refusal line in a shell script);
  3. a .py file sits directly in authoring/ (authoring/ now holds only the archive);
  4. a derived file is stale: data/history/timeline.yaml must equal a rebuild from data/history (tools/build_history.py).

  python3 tools/check_sot.py
"""
import glob, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ARCHIVES = ("authoring/archive/", "tools/archive/")

# Scripts that may touch data/ without the dry-run guard, and why. Keep this list short; a new entry needs a reason
# that keeps data/ YAML the only place facts are edited.
DECLARED = {
    # derived files: rebuilt from canonical data only, never edited by hand
    "tools/build_history.py": "derived: data/history/timeline.yaml from data/history/* (freshness checked below)",
    "tools/rollup_images.py": "derived: data/images/rollup/*.yaml galleries from member models' image records",
    "tools/assets_manifest.py": "derived: data/assets-manifest.json (hashes/sizes of the R2 pictures the records reference)",
    # additive registrars: add new entries, refuse to change existing ones without the flag
    "tools/fetch.py": "registrar: adds a new source to data/sources/<brand>.yaml; changing a registered one needs the flag",
    "tools/source_copies.py": "reports saved evidence availability and refreshes data/sources/known-copy-status.yaml",
    "tools/sources.py": "loader and editor for data/sources/<brand>.yaml (unique keys, sha256 collisions)",
    "tools/promote.py": "writes one extracted source line into a model or family claim quote",
    "tools/attribute_rows.py": "checks whole Dirt Devil attributes in the saved product panel and its catalogue record",
    "tools/spec_rows.py": "with --write, adds specs that a model page lacks from rows verify_quotes.py accepts",
    "tools/box_list.py": "with --write, adds the numbered items of the maker's \"What's in the box?\" list that verify_quotes.py accepts",
    "tools/orderable_candidates.py": "read-only inventory of replacement offers and quote failures from saved files",
    "tools/model_lists.py": "with --write, cites the maker's support list for a model's number and type, as verify_quotes.py accepts",
    "tools/fit_cards.py": "with --write, adds the parts named on ECOVACS's accessory cards to the robots their fit lines name, as verify_quotes.py accepts",
    "tools/supply_rows.py": "reads numbered supplies on archived BLACK+DECKER model pages for the checker and inventory",
    "tools/accessory_cards.py": "with --write, adds the stock numbers on the accessory cards of the maker's own page, as verify_quotes.py accepts",
    "tools/part_pages.py": "with --write, adds the parts whose own page on the maker's store lists the model, as verify_quotes.py accepts",
    "tools/series_lists.py": "with --write, adds the parts whose own page on bissell.com lists the model's series number, as verify_quotes.py accepts",
    "tools/irobot_articles.py": "checks metric rows and colour variants on German iRobot product pages without writing data",
    "tools/name_lists.py": "with --write, adds the parts whose own page on irobot.com names the machine, as verify_quotes.py accepts",
    "tools/device_lists.py": "with --write, adds the parts whose own page on the maker's store lists the model, as verify_quotes.py accepts",
    "tools/product_data.py": "with --write, cites specs from the product data in a maker's saved page that verify_quotes.py accepts",
    "tools/type_finder.py": "with --write, adds the type_basis that a Tier A page lacks from a maker's title or line verify_quotes.py accepts",
    "tools/store_records.py": "with --write, adds parts that a model page lacks from the maker's store records verify_quotes.py accepts",
    "tools/verify_quotes.py": "checks changed pages, including reviewed Numatic mode lines, the DOM preflight and PDF loc line numbers; --drop-failing restores failing pages and drops uncited appended keys",
    "tools/wayback.py": "registrar: adds Wayback lookups to data/source-archives.yaml; --recheck needs the flag",
    "tools/add_model.py": "intake: writes NEW data/models/<brand>/<id>.yaml files only (refuses an existing id) and appends new entries to data/sources-auto/<brand>.yaml; never rewrites an existing record",
    "tools/gap_report.py": "reads data/models; writes site/out/model-gaps.md/.json and cache/crawl only",
    "tools/bulk_match_tier_c.py": "reads data/models tier C pages; writes a candidate report to stdout or --output (refuses data/) and cache/bulk-match only",
    "tools/test_bulk_match_tier_c.py": "offline unit tests for the Tier C bulk matcher; writes only temp directories",
    "tools/test_title_type.py": "offline type_basis tests; write saved pages and a checked list only in temporary directories",
    # guarded modes / helpers
    "tools/imagetypes.py": "library; `stamp` mode calls sot.require_flag()",
    "tools/author.py": "dump() refuses unless an archived generator activated sot.guard()",
    "tools/sot.py": "the guard itself",
    "tools/assetlib.py": "library; manifest paths only",
    # read data/, write reports/, cache/ or site/out only
    "tools/validate.py": "writes reports/validation.json",
    "tools/sitecheck.py": "writes reports/",
    "tools/a11ycheck.py": "writes reports/",
    "tools/perfbudget.py": "writes reports/",
    "tools/launch_check.py": "writes reports/",
    "tools/measure_checklist.py": "writes reports/",
    "tools/tierb_qa.py": "writes cache/qa and reports/",
    "tools/test_public_build.py": "builds into a temp dir",
    "tools/check_sot.py": "this check",
    "tools/commons.py": "writes cache/commons",
    "tools/commons_more.py": "writes cache/commons",
    "tools/crawl.py": "writes cache/crawl",
    "tools/evidence.py": "copies capture bytes to $EVIDENCE_DIR/by-sha256 when that directory already exists; does not create it or edit data/",
    "tools/test_evidence_store.py": "tests the evidence-store copy; writes only temp directories",
    "site/build.py": "writes site/out only",
    "site/features.py": "writes site/out only",
}
WRITE = re.compile(r"""open\([^)]*,\s*["'][wax]b?\+?["']|\.write_text\(|\.write_bytes\(|os\.(remove|unlink|replace|rename)\(|shutil\.(copy\w*|move|rmtree)\(|json\.dump\(|yaml\.(safe_)?dump\([^)]*open\(""")
DATA = re.compile(r"""["']data["']|["']data/|\bDATA\b|MANIFEST""")
GUARD = re.compile(r"sot\.(guard|require_flag)\(")


def scan():
    errs, seen = [], []
    files = [f for pat in ("authoring/**/*.py", "tools/**/*.py", "site/**/*.py", "authoring/**/*.sh", "tools/**/*.sh")
             for f in glob.glob(os.path.join(ROOT, pat), recursive=True)]
    for fp in sorted(set(files)):
        rel = os.path.relpath(fp, ROOT).replace(os.sep, "/")
        src = open(fp, encoding="utf-8", errors="replace").read()
        if rel.startswith(ARCHIVES):
            if rel.endswith(".py") and "_sot.guard(__file__)" not in src:
                errs.append(f"{rel}: archived script without the tools/sot.py guard header")
            if rel.endswith(".sh") and "i-know-this-overwrites-canonical-data" not in src:
                errs.append(f"{rel}: archived shell script without the flag check")
            continue
        if rel.startswith("authoring/"):
            errs.append(f"{rel}: authoring/ holds only the archive; edit data/ YAML directly (reports/data-sot.md)")
            continue
        if rel.endswith(".sh") and re.search(r"python3?\s+(authoring|tools/archive)/", src):
            errs.append(f"{rel}: shell script runs an archived generator")
        writes, data = WRITE.search(src), DATA.search(src)
        if writes and data:
            seen.append(rel)
            if rel not in DECLARED and not GUARD.search(src):
                errs.append(f"{rel}: writes files and refers to data/, but is neither guarded (tools/sot.py) nor declared in tools/check_sot.py DECLARED")
    for rel in DECLARED:
        if not os.path.exists(os.path.join(ROOT, rel)):
            errs.append(f"{rel}: declared in tools/check_sot.py but missing (remove the entry)")
    return errs, seen


def derived_fresh():
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "build_history.py"), "--check"], capture_output=True, text=True)
    return [] if r.returncode == 0 else [f"data/history/timeline.yaml: {(r.stdout + r.stderr).strip()}"]


def main():
    errs, seen = scan()
    errs += derived_fresh()
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import sources as source_registry
    errs += source_registry.registry_errors(ROOT)
    print(f"single source of truth: {len(seen)} live scripts touch data/ paths (all declared or guarded); "
          f"archived generators: {len(glob.glob(os.path.join(ROOT, 'authoring/archive/*.py')) + glob.glob(os.path.join(ROOT, 'tools/archive/*.py')))}")
    for e in errs:
        print("SOT ERROR", e)
    print("check_sot: OK" if not errs else f"check_sot: {len(errs)} error(s)")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
