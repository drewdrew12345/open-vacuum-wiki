#!/usr/bin/env python3
"""What a picture *is* (image_type), separate from where it came from (kind) and its licence.

Only a real picture of the thing ("photo") may be a page's lead (infobox) image. Everything else - manual
pages, spec/data sheets, diagrams, patent drawings, marketing graphics, logos - can only sit in the gallery,
with an honest label in the caption, or be left off the page.

  python3 tools/imagetypes.py stamp     # write image_type into every data/images/**/*.yaml record (idempotent)
  python3 tools/imagetypes.py report    # counts per type, and every set whose role: lead is not a photo

Rules (first match wins): an explicit `image_type` on the record; an entry in tools/image_types.yaml
(per file, from the visual audit, see /workspace/image-audit.md); kind patent -> patent_drawing; a page
rendered from a PDF (img/demo/manuals/, or a rollup copy of one) -> spec_sheet / diagram / manual_page by
its title; a title/depicts/file naming a sheet, schematic, diagram or logo -> that; otherwise photo.
build.py and validate.py import this module so the same rules apply everywhere.
"""
import os, re, sys, glob

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OVERRIDES = os.path.join(ROOT, "tools", "image_types.yaml")

TYPES = {
    "photo": "photo of the product, person, place or thing",
    "detail": "close-up of one part (not the whole machine)",
    "marketing_graphic": "maker's marketing tile: product with large text, charts or badges",
    "infographic": "feature / what's-in-the-box / comparison graphic",
    "diagram": "diagram, schematic or exploded parts drawing",
    "spec_sheet": "spec or data sheet / catalog page",
    "manual_page": "page of a manual or user guide",
    "patent_drawing": "patent drawing",
    "illustration": "drawing or period advertisement illustration",
    "logo": "logo or wordmark",
    "video_still": "video thumbnail or still with player controls",
}
LEAD_TYPES = {"photo"}
# pages about an event or a technology may fall back to a drawing of it when no photo exists
LEAD_FALLBACK = {"history_event": ["patent_drawing", "illustration"], "tech_milestone": ["patent_drawing", "illustration"]}
LABEL = {  # caption prefix for non-photos shown in a gallery
    "detail": "Close-up", "marketing_graphic": "Maker's marketing graphic", "infographic": "Maker's infographic",
    "diagram": "Diagram", "spec_sheet": "Spec sheet", "manual_page": "Manual page", "patent_drawing": "Patent drawing",
    "illustration": "Illustration", "logo": "Logo", "video_still": "Video still",
}
_SHEET = re.compile(r"data ?sheet|spec(ification)? sheet|\bspecs?\b|catalog(ue)?|brochure|sell sheet", re.I)
_DIAG = re.compile(r"schematic|exploded|parts (list|diagram|breakdown)|diagram|wiring", re.I)
_LOGO = re.compile(r"\blogo\b|wordmark", re.I)

_over = None
def overrides():
    global _over
    if _over is None:
        _over = {}
        if os.path.exists(OVERRIDES):
            import yaml
            for e in (yaml.safe_load(open(OVERRIDES)) or {}).get("files") or []:
                _over[e["file"]] = e["image_type"]
    return _over

def derive(im):
    """image_type from the rules, ignoring any explicit value on the record"""
    f = im.get("file") or ""
    ov = overrides()
    if f in ov: return ov[f]
    src = im.get("rollup_of") or ""
    if src in ov: return ov[src]
    # rollup copies are named img/rollup/<...>/<original path with / -> -->
    flat = f.replace("--", "/")
    for k, v in ov.items():
        if flat.endswith(k.removeprefix("img/")): return v
    text = " ".join(str(im.get(k) or "") for k in ("title", "depicts", "alt"))
    if im.get("kind") == "patent" or "/patents/" in flat: return "patent_drawing"
    if "/manuals/" in flat or "rendered from the pdf" in (im.get("modified") or "").lower():
        if _DIAG.search(text): return "diagram"
        if _SHEET.search(text): return "spec_sheet"
        return "manual_page"
    # pictures cut out of a maker's PDF or taken from a product page: the title names the
    # source document, not the picture, so text rules do not apply (use an override instead)
    if "/pdfphotos/" in flat or "/demo/web/" in flat: return "photo"
    if _LOGO.search(text) or _LOGO.search(os.path.basename(f)): return "logo"
    if _DIAG.search(text): return "diagram"
    if re.search(r"data ?sheet|spec(ification)? sheet", text, re.I): return "spec_sheet"
    return "photo"

def image_type(im):
    t = im.get("image_type")
    return t if t in TYPES else derive(im)

def is_photo(im):
    return image_type(im) in LEAD_TYPES

def pick_lead(imgs, target_kind):
    """index of the picture to show as lead, or None (show no lead rather than a wrong one)"""
    for i, im in enumerate(imgs):
        if is_photo(im): return i
    for t in LEAD_FALLBACK.get(target_kind, []):
        for i, im in enumerate(imgs):
            if image_type(im) == t: return i
    return None

def _files():
    return sorted(glob.glob(os.path.join(ROOT, "data", "images", "**", "*.yaml"), recursive=True))

def stamp():
    """write image_type into every record and keep role: lead only on the set's real lead"""
    import yaml
    n = changed = 0
    for fp in _files():
        d = yaml.safe_load(open(fp))
        if not d or d.get("kind") != "image_set": continue
        before = yaml.safe_dump(d, sort_keys=False, allow_unicode=True, width=200)
        imgs = d.get("images") or []
        for im in imgs:
            t = derive(im) if im.get("image_type") not in TYPES or im.get("image_type") == "photo" else im["image_type"]
            new = {}
            for k, v in im.items():
                if k == "image_type": continue
                new[k] = v
                if k == "kind": new["image_type"] = t
            if "image_type" not in new: new["image_type"] = t
            im.clear(); im.update(new); n += 1
        # role: lead only on a photo (or the allowed fallback); a non-photo marked lead becomes gallery
        for im in imgs:
            if im.get("role") == "lead" and not is_photo(im) and image_type(im) not in LEAD_FALLBACK.get(d.get("target_kind"), []):
                im["role"] = "gallery"
                if max(int(im.get("width") or 0), int(im.get("height") or 0)) > 480: _gallery_copy(im)
        if not any(im.get("role") == "lead" for im in imgs):
            i = pick_lead(imgs, d.get("target_kind"))
            if i is not None and imgs[i].get("role") != "lead" and _lead_size_ok(imgs[i]): imgs[i]["role"] = "lead"
        after = yaml.safe_dump(d, sort_keys=False, allow_unicode=True, width=200)
        if after != before:
            open(fp, "w").write(after); changed += 1
    print(f"stamped {n} records, {changed} files changed")

def _lead_size_ok(im):
    return max(int(im.get("width") or 0), int(im.get("height") or 0)) <= 800

def _gallery_copy(im):
    """a gallery slot is at most 480 px: point the record at a 480 px copy (the page's own small render when one exists)"""
    import io, hashlib
    from PIL import Image
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import assetlib
    static = assetlib.assets_dir()
    f = im["file"]; stem, ext = os.path.splitext(f)
    rel = (stem[:-2] if stem.endswith("-l") else stem + "-s") + ".jpg"
    fp = os.path.join(static, rel)
    if not os.path.exists(fp):
        with Image.open(os.path.join(static, f)) as pic:
            pic = pic.convert("RGB"); pic.thumbnail((480, 480), Image.LANCZOS)
            pic.save(fp, "JPEG", quality=80, optimize=True, progressive=True)
    data = open(fp, "rb").read()
    with Image.open(fp) as pic: w, h = pic.size
    if max(w, h) > 480:  # an existing file of that name is too big for a gallery: make a separate copy
        rel = stem + "-s.jpg"; fp = os.path.join(static, rel)
        with Image.open(os.path.join(static, f)) as pic:
            pic = pic.convert("RGB"); pic.thumbnail((480, 480), Image.LANCZOS); pic.save(fp, "JPEG", quality=80, optimize=True, progressive=True)
        data = open(fp, "rb").read()
        with Image.open(fp) as pic: w, h = pic.size
    im.update(file=rel, width=w, height=h, bytes=len(data), sha256=hashlib.sha256(data).hexdigest())

def report():
    import yaml, collections
    c = collections.Counter(); bad = []
    for fp in _files():
        d = yaml.safe_load(open(fp))
        if not d or d.get("kind") != "image_set": continue
        for im in d.get("images") or []:
            t = image_type(im); c[t] += 1
            if im.get("role") == "lead" and not is_photo(im) and t not in LEAD_FALLBACK.get(d.get("target_kind"), []):
                bad.append((os.path.relpath(fp, ROOT), im.get("file"), t))
    for t, k in c.most_common(): print(f"{k:5d} {t}")
    for b in bad: print("NON-PHOTO LEAD", *b)
    return bad

if __name__ == "__main__":
    a = sys.argv[1:2]
    if a == ["stamp"]:
        import sot; sot.require_flag("imagetypes.py stamp")  # rewrites image_type in every data/images record
        stamp()
    elif a == ["report"]: sys.exit(1 if report() else 0)
    else: print(__doc__)
