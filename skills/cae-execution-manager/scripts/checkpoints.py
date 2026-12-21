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


def index(case, n, required, save, restore=False, before=float("inf")):
    roots = [case] if n == 1 else [case / f"processor{i}" for i in range(n)]
    catalog = case.parent / "checkpoints.json"
    saved = json.loads(catalog.read_text()) if catalog.exists() else {}
    common = set.intersection(*(times(r) for r in roots))
    for t in sorted(common, key=float, reverse=True):
        if float(t) >= before or (not restore and t in saved):
            continue
        current = [manifest(r / t, required if float(t) else ["U", "p"]) for r in roots]
        if None in current:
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
