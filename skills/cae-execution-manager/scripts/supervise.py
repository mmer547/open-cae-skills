"""Supervise a local manager tree. Pause via <out>.pause, continue by removing it."""

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

import psutil

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("batch")
p.add_argument("out", type=Path)
for k in ["seconds", "rss-mib", "min-free-mib"]:
    p.add_argument("--" + k, type=float)
p.add_argument("--prefix")
p.add_argument("--recover", action="store_true")
p.add_argument("--execute", action="store_true", required=True)
a = p.parse_args()
cmd = [sys.executable, Path(__file__).with_name("run.py"), a.batch, a.out, "--execute"]
if a.prefix:
    cmd += ["--prefix", a.prefix]
if a.recover:
    cmd.append("--recover")
pause = Path(str(a.out) + ".pause")
a.out.parent.mkdir(exist_ok=True, parents=True)
with open(str(a.out) + ".resources", "x" if not a.recover else "a") as trace:
    proc = psutil.Popen(cmd)
    start = time.monotonic()
    try:
        while proc.poll() is None:
            tree = [proc] + proc.children(recursive=True)
            rss = 0
            active = []
            progress = {}
            for child in tree:
                try:
                    rss += child.memory_info().rss / 2**20
                    name = child.name()
                    active.append(name)
                    courant = name.startswith(
                        ("starter_linux", "engine_linux", "th_to_csv_linux")
                    )
                    if courant or name in (
                        "ccx",
                        "ElmerSolver",
                        "SU2_CFD",
                        "SU2_CFD_AD",
                        "SU2_DOT_AD",
                        "SU2_DEF",
                    ):
                        cwd = Path(child.cwd())
                        if a.out.resolve() in cwd.parents:
                            files = [
                                cwd / "test.sta",
                                cwd / "history.csv",
                                cwd / "adj.csv",
                                cwd / (name + ".log"),
                                cwd.parent / "solver.log",
                            ]
                            if courant:
                                # OpenCourant writes cycle tables to the numbered listing.
                                files = [
                                    *cwd.glob("*_000?.out"),
                                    cwd / "engine.log",
                                    cwd / "starter.log",
                                ]
                            for f in files:
                                if f.is_file():
                                    with f.open("rb") as stream:
                                        stream.seek(max(0, f.stat().st_size - 512))
                                        lines = (
                                            stream.read()
                                            .decode(errors="replace")
                                            .strip()
                                            .splitlines()
                                        )
                                    if lines:
                                        progress[
                                            str(f.relative_to(a.out.resolve()))
                                        ] = lines[-1]
                except (psutil.NoSuchProcess, FileNotFoundError):
                    pass
            free = shutil.disk_usage(a.out.parent).free / 2**20
            elapsed = time.monotonic() - start
            reason = next(
                (
                    k
                    for k, v, limit in [
                        ("time", elapsed, a.seconds),
                        ("rss", rss, a.rss_mib),
                        ("storage", -free, -a.min_free_mib if a.min_free_mib else None),
                    ]
                    if limit is not None and v >= limit
                ),
                None,
            )
            print(
                json.dumps(
                    {
                        "seconds": elapsed,
                        "rss_mib": rss,
                        "free_mib": free,
                        "active": active,
                        "progress": progress,
                        "stop": reason,
                        "paused": pause.exists(),
                    }
                ),
                file=trace,
                flush=True,
            )
            if reason:
                raise SystemExit(75)
            if pause.exists():
                for c in tree:
                    try:
                        c.suspend()
                    except (psutil.NoSuchProcess, FileNotFoundError):
                        pass
                while pause.exists():
                    time.sleep(0.1)
                for c in reversed(tree):
                    try:
                        c.resume()
                    except (psutil.NoSuchProcess, FileNotFoundError):
                        pass
            time.sleep(0.1)
        sys.exit(proc.returncode)
    finally:
        if proc.poll() is None:
            proc.suspend()
            for child in reversed(proc.children(recursive=True)):
                try:
                    child.kill()
                except (psutil.NoSuchProcess, FileNotFoundError):
                    pass
            proc.kill()
            proc.wait()
