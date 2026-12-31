#!/usr/bin/env python3
"""Public-build image safety test.

  python3 tools/test_public_build.py

1. Builds WIKI_PUBLIC=1 into a temp dir. The build itself forces public image mode (site/build.py PUBLIC_BUILD) and
   exits 1 if any rendered page shows an unlicensed-demo picture, a manual-page render or a "Demo placeholder" label.
2. Re-scans that output here, independently of the build's own check.
3. Checks the scanner catches a planted leak (so a silent no-op scanner cannot pass).
4. Checks robots/noindex rules of the public build: /known/ crawlable but noindex; search.html noindex; a model page
   without a spec table is noindex; the sitemap lists a model or family page exactly when that page is indexable.
The default private demo build is not touched (it keeps showing flagged demo pictures).
"""
import os, re, subprocess, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "site"))
os.environ.pop("WIKI_PUBLIC", None)
import build  # noqa: E402  (imported in demo mode; only the scanner is used)

fails = []
with tempfile.TemporaryDirectory() as td:
    out = Path(td) / "pub"
    r = subprocess.run([sys.executable, str(ROOT / "site" / "build.py"), "--out", str(out)], env={**os.environ, "WIKI_PUBLIC": "1"},
                       capture_output=True, text=True)
    if r.returncode != 0:
        fails.append("WIKI_PUBLIC=1 build failed:\n" + r.stderr[-2000:])
    else:
        leaks = build.public_image_leaks(out)
        if leaks: fails.append(f"{len(leaks)} leaking pages, e.g. {leaks[:5]}")
        n_img = sum(len(re.findall(r"<img ", p.read_text(encoding="utf-8"))) for p in out.rglob("*.html"))
        print(f"public build: {sum(1 for _ in out.rglob('*.html'))} pages, {n_img} <img> tags, 0 unlicensed expected; leaks={len(leaks)}")
        planted = out / "zz-planted.html"
        planted.write_text('<p><span class="badge demo-img">Demo placeholder, not licensed</span></p>', encoding="utf-8")
        if not any(f == "zz-planted.html" for f, _ in build.public_image_leaks(out)): fails.append("scanner missed a planted demo label")
        planted.unlink()
        robots = (out / "robots.txt").read_text()
        if "Disallow: /known/" in robots: fails.append("robots.txt blocks /known/, so crawlers never see its noindex")
        kn = next((out / "known").glob("*.html"), None)
        if kn and "noindex" not in kn.read_text(encoding="utf-8"): fails.append(f"{kn.name} is not noindex")
        if 'content="index,follow"' in (out / "search.html").read_text(encoding="utf-8"): fails.append("search.html is indexable")
        sm = (out / "sitemap.xml").read_text(encoding="utf-8")
        if "/known/" in sm or "search.html" in sm: fails.append("sitemap lists a noindex page")
        listed = set(re.findall(r"<loc>[^<]*?/((?:models|families)/[^<]+)</loc>", sm))
        indexable, no_specs = set(), set()
        for p in [*(out / "models").glob("*.html"), *(out / "families").glob("*.html")]:
            page, rel = p.read_text(encoding="utf-8"), p.relative_to(out).as_posix()
            if 'name="robots" content="index,follow"' in page: indexable.add(rel)
            # Look for the rendered measurements, independently of the lead or any empty-state wording.
            if rel.startswith("models/") and 'data-specs="1"' not in page:
                no_specs.add(rel)
                if 'name="robots" content="noindex' not in page:
                    fails.append(f"{rel} has no spec table and lacks a noindex tag")
        print(f"model and family pages: {len(indexable)} indexable, {len(no_specs)} without specs")
        if not indexable or not no_specs: fails.append("found no indexable pages or no pages without specs; the check below would pass on nothing")
        if indexable & no_specs: fails.append(f"{len(indexable & no_specs)} pages without specs are indexable, e.g. {sorted(indexable & no_specs)[:5]}")
        if listed != indexable: fails.append(f"sitemap and robots tags disagree on {len(listed ^ indexable)} pages, e.g. {sorted(listed ^ indexable)[:5]}")
for f in fails: print("FAIL:", f)
print("OK" if not fails else f"{len(fails)} failure(s)")
sys.exit(1 if fails else 0)
