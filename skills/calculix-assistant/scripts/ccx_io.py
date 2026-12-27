"""Shared command-line handling for generated CalculiX examples."""

import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess


def digest(path):
    with path.open("rb") as stream:
        h = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            h.update(chunk)
        return h.hexdigest()


def executable(name):
    location = shutil.which(name)
    if not location:
        raise ValueError("cannot find CalculiX, specify --ccx PATH")
    return Path(location).resolve()


def solve(out, solver):
    log = out / "solver.log"
    with log.open("xb") as stream:
        process = subprocess.run(
            [solver, "test"], cwd=out, stdout=stream, stderr=subprocess.STDOUT, timeout=120
        )
    text = log.read_text(encoding="utf8", errors="replace")
    if process.returncode or "*ERROR" in text or "Job finished" not in text:
        raise ValueError(f"CalculiX did not finish successfully, see {log}")
    version = re.search(r"CalculiX Version ([\d.]+)", text)
    return version.group(1) if version else "unknown"


def report(out, result):
    (out / "result.json").write_text(
        json.dumps(result, indent=2, allow_nan=False) + "\n", encoding="utf8"
    )
    print(json.dumps(result, allow_nan=False))
    return 1 if result["status"] == "review" else 0
