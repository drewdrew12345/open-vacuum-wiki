#!/usr/bin/env python3
"""Canonical source registry, sharded by brand.

`data/sources/<brand>.yaml` holds the hand-registered sources (what used to be the single
`data/sources.yaml`). `data/sources-auto/<brand>.yaml` is unchanged. Every reader and writer
goes through this module so a key cannot land in two shards unnoticed.

Shard choice (`shard_for_key`): the longest existing brand slug that is a prefix of the key,
then a fixed alias of the key's first token (`bd` -> `blackanddecker`, and the same kind of
existing brand spelling), then a brand slug that appears as its own hyphen-separated token,
then the key's first token (publisher namespaces such as `cpsc` that are not a brand).

`# @ord N` comments record each key's position in the pre-split registry. Loading sorts by
that number, then appends `sources-auto` in filename order, which is the order the site
build used when everything lived in one file. New keys get the next number, so they sort
after the historical registry instead of reshuffling it.

  python3 -c 'import sources; print(len(sources.load_sources()))'
"""
import glob, os, re, sys
import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# First token of a key -> existing brand slug, when the key does not already start with that slug.
PREFIX_ALIAS = {
    "bd": "blackanddecker",
    "elux": "electrolux",
    "rowentausa": "rowenta",
    "myhenry": "numatic",
}

_KEY_LINE = re.compile(r"^[^ \t#:][^:]*:\s*(?:#.*)?$")
_ORD = re.compile(r"^(?:# @ord (\d+)\n)+")


def repo_root(root=None):
    return os.path.abspath(root or ROOT)


def shard_dir(root=None):
    return os.path.join(repo_root(root), "data", "sources")


def auto_dir(root=None):
    return os.path.join(repo_root(root), "data", "sources-auto")


def collisions_path(root=None):
    return os.path.join(shard_dir(root), "known-sha-collisions.yaml")


def gap_mono(root=None):
    return os.path.join(repo_root(root), "tools", "gap_sources.yaml")


def gap_dir(root=None):
    return os.path.join(repo_root(root), "tools", "gap_sources")


def _yaml_files(directory):
    if not os.path.isdir(directory):
        return []
    out = []
    for name in sorted(os.listdir(directory)):
        if not name.endswith((".yaml", ".yml")):
            continue
        if name.startswith(("known-", "_")):
            continue
        out.append(os.path.join(directory, name))
    return out


def load_gap_conf(root=None):
    """Brand gap config. Shards under tools/gap_sources/ win when present; otherwise the monolith."""
    root = repo_root(root)
    files = _yaml_files(gap_dir(root))
    mono = gap_mono(root)
    if files:
        merged = {}
        for fp in files:
            doc = yaml.safe_load(open(fp, encoding="utf-8")) or {}
            if not isinstance(doc, dict):
                raise SystemExit(f"{fp}: gap shard is not a mapping")
            for key, val in doc.items():
                if key in merged:
                    raise SystemExit(f"duplicate gap-source brand {key} (also in another shard)")
                merged[key] = val
        return merged
    if os.path.isfile(mono):
        return yaml.safe_load(open(mono, encoding="utf-8")) or {}
    return {}


def brand_names(root=None):
    """Existing brand slugs: model/family directories, checklists, crawl config, gap config, auto shards."""
    root = repo_root(root)
    names = set()
    for sub in ("models", "families"):
        d = os.path.join(root, "data", sub)
        if os.path.isdir(d):
            names.update(x for x in os.listdir(d) if os.path.isdir(os.path.join(d, x)) and not x.startswith("."))
    checks = os.path.join(root, "tools", "gap_checklists")
    if os.path.isdir(checks):
        names.update(os.path.splitext(f)[0] for f in os.listdir(checks) if f.endswith((".yaml", ".yml")))
    crawl = os.path.join(root, "tools", "crawl_brands.yaml")
    if os.path.isfile(crawl):
        doc = yaml.safe_load(open(crawl, encoding="utf-8")) or {}
        names.update(k for k in doc if isinstance(k, str) and not k.startswith("_"))
    for key in load_gap_conf(root):
        if isinstance(key, str) and not key.startswith("_"):
            names.add(key)
    for fp in _yaml_files(auto_dir(root)):
        stem = os.path.splitext(os.path.basename(fp))[0]
        if stem.endswith("-parts"):
            stem = stem[:-6]
        names.add(stem)
    return names


def shard_for_key(key, brands):
    """File stem under data/sources/ for this source key. See the module docstring."""
    key = str(key)
    cands = [b for b in brands if key == b or key.startswith(b + "-")]
    if cands:
        return max(cands, key=len)
    token = key.split("-", 1)[0]
    aliased = PREFIX_ALIAS.get(token)
    if aliased:
        return aliased
    parts = key.split("-")
    hit = [b for b in brands if b in parts]
    if hit:
        return max(hit, key=lambda b: (len(b), -parts.index(b)))
    return token


def shard_path(root, stem):
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", stem or ""):
        raise SystemExit(f"refused: source shard name {stem!r} is not a brand slug")
    return os.path.join(shard_dir(root), stem + ".yaml")


def split_blocks(text):
    """Top-level YAML documents inside one mapping file. Comment lines stay with the following key."""
    lines = text.splitlines(keepends=True)
    blocks, buf = [], []

    def flush():
        raw = "".join(buf)
        if raw.strip():
            blocks.append(raw)

    for line in lines:
        body = line.rstrip("\n")
        is_key = bool(body) and not body[0].isspace() and not body.startswith("#") and _KEY_LINE.match(body)
        is_ord = body.startswith("# @ord ")
        started = any(l.strip() and not l.startswith("#") for l in buf)
        # `# @ord` belongs to the next key. A comment that is not an ord stays with the key it precedes.
        if started and (is_key or is_ord):
            flush()
            buf = [line]
        else:
            buf.append(line)
    flush()
    return blocks


def parse_blocks(text):
    """-> [(ord or None, key, entry, raw_without_ord_comment)]. One top-level key per block."""
    out = []
    for raw0 in split_blocks(text):
        raw = raw0
        ord_ = None
        m = _ORD.match(raw)
        if m:
            ords = [int(n) for n in re.findall(r"# @ord (\d+)", m.group(0))]
            ord_ = ords[-1]
            raw = raw[m.end():]
        if not raw.endswith("\n"):
            raw += "\n"
        data = yaml.safe_load(raw)
        if not data:
            continue
        if not isinstance(data, dict) or len(data) != 1:
            raise SystemExit(f"source block is not a single key:\n{raw[:200]}")
        key, entry = next(iter(data.items()))
        if not isinstance(entry, dict):
            raise SystemExit(f"source {key} is not a mapping")
        out.append((ord_, str(key), entry, raw))
    return out


def _read_blocks(path):
    """One block per top-level key.

    Files without `# @ord` are one YAML mapping (auto shards, a monolith, a hand edit). Loading the
    whole file keeps anchors that point at an earlier key. `@ord` shards are split so each key keeps
    the verbatim text copied out of the monolith.
    """
    if not os.path.isfile(path):
        return []
    text = open(path, encoding="utf-8").read()
    if "# @ord " not in text:
        data = yaml.safe_load(text) or {}
        if not isinstance(data, dict):
            raise SystemExit(f"{path} is not a mapping")
        out = []
        for key, entry in data.items():
            if not isinstance(entry, dict):
                raise SystemExit(f"{path}: source {key} is not a mapping")
            out.append((None, str(key), entry, None))
        return out
    return parse_blocks(text)


def _write_blocks(path, blocks):
    parts = []
    for ord_, _key, entry, raw in blocks:
        if raw is None:
            raw = yaml.safe_dump({_key: entry}, sort_keys=False, allow_unicode=True, width=10**6)
        if not raw.endswith("\n"):
            raw += "\n"
        if ord_ is not None:
            parts.append(f"# @ord {ord_}\n")
        parts.append(raw)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if not parts:
        if os.path.isfile(path):
            os.remove(path)
        return
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(parts))


def _monolith_path(root):
    return os.path.join(repo_root(root), "data", "sources.yaml")


def _canonical_blocks(root):
    """Blocks of the canonical registry. Shards win when any exist; otherwise data/sources.yaml."""
    root = repo_root(root)
    files = _yaml_files(shard_dir(root))
    if files:
        blocks = []
        for fp in files:
            blocks.extend(_read_blocks(fp))
        return blocks
    mono = _monolith_path(root)
    if os.path.isfile(mono):
        blocks = _read_blocks(mono)
        # Historical file order is the site order. Number anything that has no @ord.
        numbered = []
        for i, (ord_, key, entry, raw) in enumerate(blocks):
            numbered.append((i if ord_ is None else ord_, key, entry, raw))
        return numbered
    return []


def _ordered_canonical(blocks):
    """Duplicate-key messages, then (key, entry) in registry order."""
    dups = []
    seen = {}
    for ord_, key, entry, _raw in blocks:
        if key in seen:
            dups.append(key)
        seen[key] = (ord_, entry)
    ranked = sorted(seen.items(), key=lambda kv: (kv[1][0] is None, kv[1][0] if kv[1][0] is not None else 0, kv[0]))
    return dups, [(k, v[1]) for k, v in ranked]


def load_auto(root=None):
    """sid -> (brand, entry), filename order, then order inside the file. `-parts` files keep the brand stem."""
    root = repo_root(root)
    out = {}
    for fp in _yaml_files(auto_dir(root)):
        stem = os.path.splitext(os.path.basename(fp))[0]
        brand = stem[:-6] if stem.endswith("-parts") else stem
        for _ord, key, entry, _raw in _read_blocks(fp):
            if key in out:
                raise SystemExit(f"duplicate source key {key} in data/sources-auto/")
            out[key] = (brand, entry)
    return out


def load_sources(root=None, include_auto=True):
    """Ordered source id -> entry. Raises on a key that appears twice."""
    dups, pairs = _ordered_canonical(_canonical_blocks(root))
    if dups:
        raise SystemExit("duplicate source keys across data/sources/: " + ", ".join(sorted(set(dups))[:20]))
    reg = dict(pairs)
    if include_auto:
        for sid, (_brand, entry) in load_auto(root).items():
            if sid in reg:
                raise SystemExit(f"duplicate source key {sid} in data/sources/ and data/sources-auto/")
            reg[sid] = entry
    return reg


def load_known_collisions(root=None):
    """sha256 -> set of keys blessed at shard-split time. Missing file -> {}."""
    path = collisions_path(root)
    if not os.path.isfile(path):
        return {}
    doc = yaml.safe_load(open(path, encoding="utf-8")) or []
    out = {}
    for row in doc:
        if not isinstance(row, dict):
            continue
        out[str(row.get("sha256"))] = set(row.get("keys") or [])
    return out


def sha_collisions(reg):
    """sha256 -> [keys] for hashes registered more than once. Keys with no sha256 are skipped."""
    groups = {}
    for key, entry in reg.items():
        sha = (entry or {}).get("sha256")
        if sha:
            groups.setdefault(str(sha), []).append(key)
    return {sha: sorted(keys) for sha, keys in groups.items() if len(keys) > 1}


def registry_errors(root=None):
    """Unique keys (load_sources raises) and sha256 values that gained a key since the split."""
    root = repo_root(root)
    errs = []
    try:
        reg = load_sources(root, include_auto=True)
    except SystemExit as e:
        return [str(e)]
    known = load_known_collisions(root)
    if sha_collisions(reg) and not os.path.isfile(collisions_path(root)):
        errs.append("data/sources/known-sha-collisions.yaml is missing (run tools/migrate_shared_split.py)")
    for sha, keys in sorted(sha_collisions(reg).items()):
        allowed = known.get(sha)
        if allowed is None or not set(keys) <= allowed:
            errs.append(f"sha256 {sha} is registered under more than one key: {', '.join(keys)}")
    return errs


def _max_ord(root):
    best = -1
    for _ord, _key, _entry, _raw in _canonical_blocks(root):
        if _ord is not None and _ord > best:
            best = _ord
    return best


def upsert_entry(key, entry, allow_change=False, root=None):
    """Insert or replace one canonical source. Refuses to change an existing entry unless allow_change."""
    root = repo_root(root)
    if not isinstance(entry, dict):
        raise SystemExit(f"refused: source {key} is not a mapping")
    brands = brand_names(root)
    stem = shard_for_key(key, brands)
    path = shard_path(root, stem)
    # A monolith still on disk is the registry; do not also write a shard beside it.
    mono = _monolith_path(root)
    if os.path.isfile(mono) and not _yaml_files(shard_dir(root)):
        blocks = _read_blocks(mono)
        target = mono
    else:
        blocks = _read_blocks(path)
        target = path
        for ord_, other, ent, raw in _canonical_blocks(root):
            if other == key and shard_for_key(other, brands) != stem:
                raise SystemExit(f"refused: source {key} is already in shard {shard_for_key(other, brands)}")
    found = False
    out = []
    for ord_, other, ent, raw in blocks:
        if other == key:
            if ent != entry and not allow_change:
                raise SystemExit(f"refused: would change registered source {key}")
            out.append((ord_, key, entry, None if ent != entry else raw))
            found = True
        else:
            out.append((ord_, other, ent, raw))
    if not found:
        out.append((_max_ord(root) + 1, key, entry, None))
    _write_blocks(target, out)
    return target


def delete_keys(keys, root=None):
    """Remove canonical and auto entries by id. Returns the ids actually removed."""
    root = repo_root(root)
    want = set(keys)
    removed = set()
    files = _yaml_files(shard_dir(root))
    mono = _monolith_path(root)
    if os.path.isfile(mono) and not files:
        files = [mono]
    for fp in files:
        blocks = _read_blocks(fp)
        kept = []
        for block in blocks:
            if block[1] in want:
                removed.add(block[1])
            else:
                kept.append(block)
        if len(kept) != len(blocks):
            _write_blocks(fp, kept)
    for fp in _yaml_files(auto_dir(root)):
        blocks = _read_blocks(fp)
        kept = [b for b in blocks if b[1] not in want]
        gone = [b[1] for b in blocks if b[1] in want]
        if gone:
            removed.update(gone)
            _write_blocks(fp, kept)
    return sorted(removed)


def auto_brand(filename):
    stem = os.path.splitext(os.path.basename(filename))[0]
    return stem[:-6] if stem.endswith("-parts") else stem
