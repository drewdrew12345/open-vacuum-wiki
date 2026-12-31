#!/usr/bin/env python3
"""Copy capture bytes into the store CI reads.

When EVIDENCE_DIR is set to an existing directory, a body is written to
`$EVIDENCE_DIR/by-sha256/<sha256>`. The write is a temp file in that directory,
then a hard link onto the final name, so an existing file is left untouched.
A filesystem that rejects the link with EPERM, ENOTSUP, EXDEV, or EMLINK
(the production FUSE mount returns EPERM) gets os.rename of that temp file
instead. A file already at the final name is kept when its contents hash to
the name, and refused when they do not. After a rename, the final file is
read back and refused when its sha256 does not match. The name is the content
hash, so two writers racing on the same bytes are the same object.

When EVIDENCE_DIR is unset, nothing is written. Callers that register a source
still append the registry entry, and one warning is printed. When EVIDENCE_DIR
is set but that directory does not exist, the call is refused and the directory
is not created.
"""
import errno, hashlib, os, sys, tempfile

_warned = False
# link(2) failed because this filesystem will not hard-link. rename in the same
# directory still publishes the bytes. EEXIST is handled on its own.
_LINK_FALLBACK = frozenset(
    n for n in (
        errno.EPERM,
        getattr(errno, "ENOTSUP", None),
        errno.EXDEV,
        errno.EMLINK,
    )
    if n is not None
)


def _warn_unset():
    global _warned
    if _warned:
        return
    _warned = True
    print(
        "evidence: EVIDENCE_DIR is unset; capture bytes stay in the local cache "
        "and are not written to by-sha256",
        file=sys.stderr,
    )


def _dir():
    base = os.environ.get("EVIDENCE_DIR")
    if not base:
        return None
    if not os.path.isdir(base):
        raise SystemExit(
            f"refused: EVIDENCE_DIR is set to {base} but that directory does not exist; "
            "not creating it"
        )
    return os.path.join(base, "by-sha256")


def _hash_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _same_or_refuse(path, sha):
    got = _hash_file(path)
    if got != sha:
        raise SystemExit(
            f"refused: {path} already exists and hashes to {got}, not {sha}"
        )


def store_evidence(body):
    """Write body to by-sha256/<sha256> when EVIDENCE_DIR is set. Return the sha256, or None when unset."""
    if not isinstance(body, (bytes, bytearray)):
        raise SystemExit("refused: evidence body is not bytes")
    body = bytes(body)
    dest_dir = _dir()
    if dest_dir is None:
        _warn_unset()
        return None
    sha = hashlib.sha256(body).hexdigest()
    # by-sha256 only. mkdir does not create EVIDENCE_DIR; a missing mount stays missing.
    try:
        os.mkdir(dest_dir)
    except FileExistsError:
        pass
    dest = os.path.join(dest_dir, sha)
    if os.path.isfile(dest):
        _same_or_refuse(dest, sha)
        return sha
    fd, tmp = tempfile.mkstemp(prefix="." + sha + ".", dir=dest_dir)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(body)
            f.flush()
            os.fsync(f.fileno())
        _publish(tmp, dest, sha)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass
    return sha


def _publish(tmp, dest, sha):
    """Hard-link tmp onto dest, or rename when this filesystem refuses the link."""
    try:
        os.link(tmp, dest)
    except FileExistsError:
        _same_or_refuse(dest, sha)
    except OSError as exc:
        if exc.errno not in _LINK_FALLBACK:
            raise
        _rename_into_place(tmp, dest, sha)


def _rename_into_place(tmp, dest, sha):
    """Publish by rename. A matching file already at dest is kept; a mismatch is refused.

    After the rename, the final file is read back. A torn or substituted body is refused.
    Two writers of the same sha256 are the same bytes, so that race is benign.
    """
    if os.path.isfile(dest):
        _same_or_refuse(dest, sha)
        return
    try:
        os.rename(tmp, dest)
    except FileExistsError:
        _same_or_refuse(dest, sha)
        return
    got = _hash_file(dest)
    if got != sha:
        raise SystemExit(f"refused: {dest} hashes to {got} after rename, not {sha}")


def require_evidence(sha):
    """Refuse a new registry entry whose bytes are missing or do not hash to sha.

    No-op, aside from one warning, when EVIDENCE_DIR is unset.
    """
    dest_dir = _dir()
    if dest_dir is None:
        _warn_unset()
        return
    if not isinstance(sha, str) or len(sha) != 64:
        raise SystemExit(
            "refused: registry entry has no sha256, so its bytes cannot be checked "
            f"under {dest_dir}"
        )
    path = os.path.join(dest_dir, sha)
    if not os.path.isfile(path):
        raise SystemExit(f"refused: evidence bytes for sha256 {sha} are not at {path}")
    got = _hash_file(path)
    if got != sha:
        raise SystemExit(f"refused: {path} hashes to {got}, not the registered sha256 {sha}")
