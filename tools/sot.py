"""Single source of truth guard (reports/data-sot.md).

The YAML/JSON files under data/ are the ONLY source of truth for the wiki. They are edited directly (by hand or by an
audit). Scripts that once generated them are archived under authoring/archive/ and tools/archive/ and call guard()
first thing, so by default they cannot change data/:

  python3 authoring/archive/history.py                                  # dry run: data/ untouched
  python3 authoring/archive/history.py --i-know-this-overwrites-canonical-data   # really writes data/ (rarely right)

In a dry run every write under data/ is redirected to a scratch directory (VW_SOT_SCRATCH or a new temp dir), every
delete/rename under data/ becomes a no-op, and at exit the would-be changes are summarised as a diff against data/.
Reads of a file the script already "wrote" come from the scratch copy, so multi-step scripts still behave.

Tools that legitimately keep writing under data/ are few and listed in tools/check_sot.py (derived files such as
data/history/timeline.yaml and data/images/rollup/, and the additive source registrars); everything else that writes
under data/ must call guard() or require_flag(), or tools/check_sot.py (CI) fails.
"""
import atexit, builtins, difflib, io, os, shutil, sys, tempfile

FLAG = "--i-know-this-overwrites-canonical-data"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
_state = {"active": False}


def flag_given(consume=True):
    if FLAG in sys.argv:
        if consume:
            sys.argv[:] = [a for a in sys.argv if a != FLAG]
        return True
    return os.environ.get("VW_SOT_ALLOW_WRITE") == "1"


def require_flag(what):
    """For a single mode of a live tool (e.g. `imagetypes.py stamp`): refuse unless the flag is given."""
    if not flag_given():
        sys.exit(f"refused: {what} rewrites canonical data under data/ (reports/data-sot.md). Edit the YAML directly, "
                 f"or rerun with {FLAG} if you really mean to overwrite it.")
    sys.stderr.write(f"WARNING: {what} will overwrite canonical data under data/ ({FLAG} given)\n")


def _protected():
    """data/, the shared local picture folder (tools/assetlib.py assets_dir(): every worktree uses it, and image
    generators delete 'unused' files there), then the rest of the repo and the crawl cache (cache/pdf files can be
    hard links to the picture folder's docs/). A dry run has no side effects in any of them. The first two are what
    the diff summary reports on."""
    a = os.environ.get("WIKI_LOCAL_ASSETS") or os.environ.get("WIKI_ASSETS_DIR") or "/workspace/vw-assets"
    return [DATA, os.path.realpath(a), os.path.realpath(ROOT), os.path.realpath(os.path.join(ROOT, "cache"))]


def _canonical(a):
    return any(a == r or a.startswith(r + os.sep) for r in _protected()[:2])


def _under_data(p):
    try:
        a = os.path.realpath(os.fspath(p))
    except TypeError:
        return False
    return any(a == r or a.startswith(r + os.sep) for r in _protected())


def guard(script=None):
    """Call at the top of every archived generator. Without the flag: dry run (data/ is never touched)."""
    if _state["active"]:
        return
    name = os.path.basename(script or sys.argv[0] or "script")
    if flag_given():
        sys.stderr.write(f"WARNING: {name} is an archived generator and will OVERWRITE canonical data under data/ "
                         f"({FLAG} given). Hand and audit edits in the files it writes will be lost.\n")
        _state["active"] = True
        return
    scratch = os.environ.get("VW_SOT_SCRATCH") or tempfile.mkdtemp(prefix=f"vw-sot-{name.replace('.py', '')}-")
    os.makedirs(scratch, exist_ok=True)
    _state.update(active=True, scratch=scratch, written=set(), removed=set(), name=name)
    sys.stderr.write(f"[sot] {name}: dry run, data/ is canonical and will not be changed; would-be output goes to {scratch}\n")

    real_open, real_io_open = builtins.open, io.open
    real = {k: getattr(os, k) for k in ("remove", "unlink", "replace", "rename", "makedirs", "mkdir", "rmdir")}
    real_sh = {k: getattr(shutil, k) for k in ("copyfile", "copy", "copy2", "move", "rmtree", "copytree")}

    def spath(p):
        a = os.path.realpath(os.fspath(p))
        if a == DATA or a.startswith(DATA + os.sep):
            return os.path.join(scratch, os.path.relpath(a, ROOT))
        for r in _protected()[1:]:
            if a == r or a.startswith(r + os.sep):
                return os.path.join(scratch, "_assets", os.path.relpath(a, r))
        return os.path.join(scratch, "_other", a.lstrip(os.sep))

    def gopen(file, mode="r", *a, **k):
        if isinstance(file, int) or not _under_data(file):
            return real_open(file, mode, *a, **k)
        sp = spath(file)
        if any(c in mode for c in "wax+"):
            real["makedirs"](os.path.dirname(sp), exist_ok=True)
            if ("a" in mode or "+" in mode) and not os.path.exists(sp) and os.path.exists(file):
                real_sh["copyfile"](file, sp)
            _state["written"].add(os.path.realpath(os.fspath(file)))
            return real_open(sp, mode, *a, **k)
        if os.path.exists(sp):
            return real_open(sp, mode, *a, **k)
        return real_open(file, mode, *a, **k)

    def noop_rm(p, *a, **k):
        if _under_data(p):
            _state["removed"].add(os.path.realpath(os.fspath(p))); return None
        return real["remove"](p, *a, **k)

    def mk(fn):
        def f(p, *a, **k):
            if _under_data(p):
                return real["makedirs"](spath(p), exist_ok=True)
            return real[fn](p, *a, **k)
        return f

    def mv(fn):
        def f(src, dst, *a, **k):
            if _under_data(dst) or _under_data(src):
                if _under_data(dst):
                    sp = spath(dst); real["makedirs"](os.path.dirname(sp), exist_ok=True)
                    real_sh["copyfile"](src if not _under_data(src) or not os.path.exists(spath(src)) else spath(src), sp)
                    _state["written"].add(os.path.realpath(os.fspath(dst)))
                return dst
            return (real.get(fn) or real_sh[fn])(src, dst, *a, **k)
        return f

    def rmtree(p, *a, **k):
        if _under_data(p):
            _state["removed"].add(os.path.realpath(os.fspath(p))); return None
        return real_sh["rmtree"](p, *a, **k)

    def copytree(src, dst, *a, **k):
        if _under_data(dst):
            return real_sh["copytree"](src, spath(dst), *a, dirs_exist_ok=True)
        return real_sh["copytree"](src, dst, *a, **k)

    builtins.open = gopen; io.open = gopen
    os.remove = noop_rm; os.unlink = noop_rm
    os.makedirs = mk("makedirs"); os.mkdir = mk("mkdir")
    os.rmdir = lambda p, *a, **k: None if _under_data(p) else real["rmdir"](p, *a, **k)
    os.replace = mv("replace"); os.rename = mv("rename")
    shutil.copyfile = mv("copyfile"); shutil.copy = mv("copy"); shutil.copy2 = mv("copy2"); shutil.move = mv("move")
    shutil.rmtree = rmtree; shutil.copytree = copytree

    def report():
        builtins.open = real_open; io.open = real_io_open
        changed = 0; lines = []
        canon = sorted(f for f in _state["written"] if _canonical(f))
        other = len(_state["written"]) - len(canon)
        for f in canon:
            sp = spath(f)
            if not os.path.exists(sp):
                continue
            new = real_open(sp, "rb").read()
            old = real_open(f, "rb").read() if os.path.exists(f) else b""
            if new != old:
                changed += 1
                rel = os.path.relpath(f, ROOT) if f.startswith(ROOT) else f
                if b"\0" in new[:4096] or b"\0" in old[:4096]:
                    lines.append(f"binary file differs: {rel}"); continue
                new, old = new.decode("utf-8", "replace"), old.decode("utf-8", "replace")
                d = list(difflib.unified_diff(old.splitlines(), new.splitlines(), f"a/{rel}", f"b/{rel}", n=1, lineterm=""))
                lines += d[:40] + ([f"... ({len(d) - 40} more diff lines)"] if len(d) > 40 else [])
        rm = sorted((os.path.relpath(f, ROOT) if f.startswith(ROOT) else f) for f in _state["removed"] if os.path.exists(f) and _canonical(f))
        out = sys.stderr
        out.write(f"[sot] {_state['name']}: dry run finished. Files it would write in data/ or the picture folder: {len(canon)}, "
                  f"that differ: {changed}, it would delete: {len(rm)}; other writes (cache, reports) redirected: {other}. "
                  f"Nothing was changed.\n")
        if os.environ.get("VW_SOT_QUIET") != "1":
            for l in lines[:400]:
                out.write(l + "\n")
            for r in rm[:50]:
                out.write(f"would delete {r}\n")
        out.write(f"[sot] scratch output: {scratch}\n")
        summ = os.environ.get("VW_SOT_SUMMARY")
        if summ:  # machine-readable line for tools/test_sot_dryrun.py
            with real_open(summ, "a") as fh:
                fh.write(f"{_state['name']}\t{len(canon)}\t{changed}\t{len(rm)}\n")
    atexit.register(report)
