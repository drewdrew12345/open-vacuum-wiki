"""Shared helpers for binary assets (pictures, source documents) that live OUTSIDE git.

Pictures and documents are stored in Cloudflare R2 (bucket vacuum-wiki-assets, keys img/... and docs/...)
and served on the site by the Pages Functions in functions/img and functions/docs. Locally they live in an
asset directory outside the repo (default /workspace/vw-assets, override with WIKI_LOCAL_ASSETS or WIKI_ASSETS_DIR):

    <assets>/img/...   pictures referenced by data/images/**/*.yaml as file: img/...
    <assets>/docs/...  private source-document archive (manufacturer PDFs); never linked from public pages

data/assets-manifest.json (tracked) records path, sha256, size, content type and pixel size for every picture,
so the build and the checks work without the bytes (Cloudflare build, cloud agents).
"""
import hashlib, json, mimetypes, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MANIFEST = os.path.join(ROOT, "data", "assets-manifest.json")
DOCS_MANIFEST = os.path.join(ROOT, "data", "docs-manifest.json")
DEFAULT_ASSETS = "/workspace/vw-assets"
BUCKET = "vacuum-wiki-assets"
CTYPES = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".gif": "image/gif",
          ".svg": "image/svg+xml", ".avif": "image/avif", ".pdf": "application/pdf", ".txt": "text/plain; charset=utf-8",
          ".html": "text/html; charset=utf-8"}


def local_assets():
    """Asset dir when local-assets mode is on (WIKI_LOCAL_ASSETS set), else None (remote mode: bytes are in R2)."""
    p = os.environ.get("WIKI_LOCAL_ASSETS")
    return p or None


def assets_dir():
    """Where generator tools read/write asset bytes (always local; they only run on the box)."""
    return os.environ.get("WIKI_LOCAL_ASSETS") or os.environ.get("WIKI_ASSETS_DIR") or DEFAULT_ASSETS


def content_type(path):
    ext = os.path.splitext(path)[1].lower()
    return CTYPES.get(ext) or mimetypes.guess_type(path)[0] or "application/octet-stream"


def sha256_file(fp):
    h = hashlib.sha256()
    with open(fp, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def load_manifest(path=MANIFEST):
    """{'img/...': {'sha256','size','content_type','width','height'}} or {} when missing."""
    if not os.path.exists(path):
        return {}
    d = json.load(open(path, encoding="utf-8"))
    return d.get("files", d)
