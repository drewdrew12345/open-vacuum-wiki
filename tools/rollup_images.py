#!/usr/bin/env python3
"""Family and brand galleries built from their member models' pictures (no new files: the same image files and records).

  python3 tools/rollup_images.py           # -> data/images/rollup/<family|brand>--<id>.yaml (never deletes picture files)
  python3 tools/rollup_images.py --prune   # also delete img/rollup/ copies proven orphaned (see protected_files())

The asset folder (default /workspace/vw-assets) is SHARED by every worktree/branch, so small copies are only ever
created by default. With --prune a copy is deleted only when no tracked manifest (data/assets-manifest.json,
data/docs-manifest.json) and no image record (data/images/**/*.yaml) references it, in this tree, in any other git
worktree's working tree, or in any local or remote-tracking branch's committed tree.

Family page: up to 6 pictures (real photos before manual pages, sheets or drawings, which are never the lead), the lead picture of each member model first (licensed before demo), then extra member pictures.
Brand page: up to 6 pictures, one lead per model, spread over product types (licensed before demo).
Every record keeps its own license, source, author and depicts (which names the model), so captions stay exact.
"""
import os, glob, collections, yaml
import sys as _sys; _sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # picture bytes live outside git (R2); see tools/assetlib.py
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); D = os.path.join(ROOT, "data")
OUT = os.path.join(D, "images", "rollup"); FREE = {"PD", "CC0", "CC-BY", "CC-BY-SA", "PD-US-gov"}
STATIC = __import__("assetlib").assets_dir(); USED = set()
def small_copy(r):
    """A gallery slot may not be wider than 480 px: reuse a <=480 px copy of a lead picture (img/rollup/...)."""
    import io, hashlib
    from PIL import Image
    rel = "img/rollup/" + r["file"].split("img/", 1)[1].replace("/", "--")
    fp = os.path.join(STATIC, rel); USED.add(rel)
    if not os.path.exists(fp):
        with Image.open(os.path.join(STATIC, r["file"])) as im:
            im = im.convert("RGB"); im.thumbnail((480, 480), Image.LANCZOS)
            os.makedirs(os.path.dirname(fp), exist_ok=True); im.save(fp, "JPEG", quality=80, optimize=True, progressive=True)
    data = open(fp, "rb").read()
    with Image.open(fp) as im: w, h = im.size
    r = dict(r); r.update(file=rel, width=w, height=h, bytes=len(data), sha256=hashlib.sha256(data).hexdigest())
    r["modified"] = (r.get("modified") or "").rstrip(".") + "; smaller copy for galleries"
    return r
def lic_rank(im): return 0 if im.get("license") != "unlicensed-demo" else 1
import imagetypes
def rank(im): return (0 if imagetypes.is_photo(im) else 1, lic_rank(im))  # real photos first: a manual page or patent drawing is never a lead

def main():
    docs = []
    for f in glob.glob(os.path.join(D, "**", "*.yaml"), recursive=True):
        if os.sep + "rollup" + os.sep in f: continue
        try: d = yaml.safe_load(open(f))
        except Exception: continue
        if isinstance(d, dict): docs.append(d)
    models = {d["id"]: d for d in docs if d.get("kind") == "model"}
    fams = [d for d in docs if d.get("kind") == "family"]
    pics = collections.defaultdict(list)
    for d in docs:
        if d.get("kind") == "image_set" and d.get("target_kind") == "model":
            pics[d["target"]].extend(d.get("images") or [])
    for k in pics:
        pics[k].sort(key=lambda im: (rank(im), im.get("role") != "lead"))
    if os.path.isdir(OUT):
        for f in glob.glob(os.path.join(OUT, "*.yaml")): os.remove(f)
    os.makedirs(OUT, exist_ok=True); n = collections.Counter()
    def emit(tk, tid, imgs):
        out, seen = [], set()
        for im in imgs:
            if im["file"] in seen: continue
            seen.add(im["file"]); r = dict(im); r["image_type"] = imagetypes.image_type(im)
            r["role"] = "lead" if not out and imagetypes.is_photo(r) else "gallery"
            if r["role"] == "gallery" and max(r.get("width") or 0, r.get("height") or 0) > 480: r = small_copy(r)
            out.append(r)
            if len(out) >= 6: break
        if not out: return
        yaml.safe_dump({"kind": "image_set", "id": f"img-rollup-{tk}-{tid}", "target_kind": tk, "target": tid, "images": out},
                       open(os.path.join(OUT, f"{tk}--{tid}.yaml"), "w"), sort_keys=False, allow_unicode=True, width=200)
        n[tk] += 1; n[tk + "_images"] += len(out)
    for fam in fams:
        mem = [m for m in (fam.get("models") or []) if m in models] or [m["id"] for m in models.values() if m.get("family") == fam["id"]]
        firsts = sorted([pics[m][0] for m in mem if pics[m]], key=rank)
        rest = sorted([im for m in mem for im in pics[m][1:]], key=rank)
        emit("family", fam["id"], firsts + rest)
    by = collections.defaultdict(list)
    for m in models.values():
        if m.get("tier", "A") in ("A", "B") and pics[m["id"]]: by[m["brand"]].append(m)
    for b, ms in by.items():
        ms.sort(key=lambda m: (rank(pics[m["id"]][0]), m.get("tier", "A"), m["id"]))
        seen_t, first, second = set(), [], []
        for m in ms:
            (first if m.get("type") not in seen_t else second).append(pics[m["id"]][0]); seen_t.add(m.get("type"))
        emit("brand", b, first + second)
    rd = os.path.join(STATIC, "img", "rollup")
    cand = sorted(os.path.relpath(f, STATIC).replace(os.sep, "/") for f in glob.glob(os.path.join(rd, "*")))
    cand = [c for c in cand if c not in USED]
    print(dict(n), len(USED), "small copies")
    if not cand: return
    if "--prune" not in _sys.argv:
        print(f"{len(cand)} rollup copies not used by this tree; kept (shared folder; pass --prune to delete proven orphans)")
        return
    prot = protected_files()
    if prot is None: print("could not read every branch/worktree; nothing deleted"); return
    orph = [c for c in cand if c not in prot]
    for c in orph: os.remove(os.path.join(STATIC, c))
    print(f"--prune: {len(cand)} unused here, {len(cand) - len(orph)} still referenced elsewhere (kept), {len(orph)} orphans deleted")


def _refs_from_text(name, text, out):
    """collect img/... and docs/... paths from a manifest (json) or image record (yaml) text"""
    import json, re
    if name.endswith(".json"):
        try: d = json.loads(text); out.update((d.get("files", d) or {}).keys()); return
        except Exception: pass
    out.update(re.findall(r"(?:img|docs)/[^\s\"',}]+", text))


def protected_files():
    """Every picture/document path referenced by ANY tracked manifest or image record in this tree, any other git
    worktree's working tree, and any local or remote-tracking branch. None if git could not be read (then delete nothing)."""
    import subprocess
    out = set()
    def git(*a, cwd=ROOT):
        return subprocess.run(["git", *a], cwd=cwd, capture_output=True, text=True, check=True).stdout
    try:
        trees = [l.split(" ", 1)[1] for l in git("worktree", "list", "--porcelain").splitlines() if l.startswith("worktree ")]
        for t in set(trees) | {ROOT}:
            for f in ["data/assets-manifest.json", "data/docs-manifest.json"] + \
                     [os.path.relpath(x, t) for x in glob.glob(os.path.join(t, "data", "images", "**", "*.yaml"), recursive=True)]:
                fp = os.path.join(t, f)
                if os.path.exists(fp): _refs_from_text(f, open(fp, encoding="utf-8", errors="replace").read(), out)
        for ref in git("for-each-ref", "--format=%(refname)", "refs/heads", "refs/remotes").split():
            r = subprocess.run(["git", "grep", "-h", "-o", "-E", "(img|docs)/[^[:space:]\"',}]+", ref, "--",
                                "data/assets-manifest.json", "data/docs-manifest.json", "data/images"],
                               cwd=ROOT, capture_output=True, text=True)
            if r.returncode not in (0, 1): raise RuntimeError(f"git grep {ref}: {r.stderr[:200]}")
            out.update(l.strip() for l in r.stdout.splitlines() if l.strip())
    except Exception as e:
        print("protected_files:", e); return None
    return out

if __name__ == "__main__": main()
