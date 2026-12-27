"""Immutable time manifests. Quarantine later writes before rollback."""

import hashlib
import json
import re
import tempfile
from pathlib import Path


def manifest(folder, required):
    if not all((folder / f).is_file() for f in required):
        return None
    data = {}
    for f in folder.rglob("*"):
        if f.is_file():
            with f.open("rb") as stream:
                data[str(f.relative_to(folder))] = hashlib.file_digest(
                    stream, "sha256"
                ).hexdigest()
    return data


def times(folder):
    return {
        p.name
        for p in folder.iterdir()
        if p.is_dir() and re.fullmatch(r"(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?", p.name)
    }


def written(path, t):
    if not path.is_file() or not path.stat().st_size:
        return False
    if float(t) == 0:
        return True
    with path.open("rb") as f:
        f.seek(max(0, path.stat().st_size - 128))
        return bool(re.search(rb"// \*+ //\s*$", f.read()))


def rank_roots(case, n):
    return [case] if n == 1 else [case / f"processor{i}" for i in range(n)]


def required_at(t, required):
    return required if float(t) else ("U", "p")


def complete(folder, required):
    fields = required_at(folder.name, required)
    return all(written(folder / field, folder.name) for field in fields)


def read_checkpoint(roots, t, required):
    result = []
    for root in roots:
        folder = root / t
        if not complete(folder, required):
            return None
        files = manifest(folder, required_at(t, required))
        if files is None:
            return None
        result.append(files)
    return result


def verify(case, n, required, t):
    """Check the exact latest solution without rolling back or updating the index."""
    roots = rank_roots(case, n)
    catalog = case.parent / "checkpoints.json"
    if not catalog.is_file():
        raise ValueError("missing checkpoint index")
    saved = json.loads(catalog.read_text())
    if any(any(float(other) > float(t) for other in times(r)) for r in roots):
        raise ValueError("changed checkpoint: unexpected later output")
    current = read_checkpoint(roots, t, required)
    if current is None or current != saved.get(t):
        raise ValueError("changed checkpoint")


def index(case, n, required, save, restore=False, before=float("inf"), only=None):
    roots = rank_roots(case, n)
    catalog = case.parent / "checkpoints.json"
    saved = json.loads(catalog.read_text()) if catalog.exists() else {}
    common = {only} if only is not None else set.intersection(*(times(r) for r in roots))
    for t in sorted(common, key=float, reverse=True):
        if float(t) >= before or (not restore and t in saved):
            continue
        if restore and t not in saved:
            continue
        current = read_checkpoint(roots, t, required)
        if current is None:
            continue
        if restore:
            if saved.get(t) != current:
                continue
            backup = Path(tempfile.mkdtemp(dir=case.parent, prefix="rollback-"))
            for r in set(roots + [case]):
                for later in times(r):
                    if float(later) > float(t):
                        (r / later).rename(backup / (r.name + "-" + later))
            save(catalog, {k: v for k, v in saved.items() if float(k) <= float(t)})
            return t
        saved[t] = current
    if restore:
        raise ValueError("no intact indexed checkpoint")
    save(catalog, saved)
