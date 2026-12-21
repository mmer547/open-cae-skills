"""Compare clean solver metrics with an interrupted and resumed batch."""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("prefix")
p.add_argument("out", type=Path)
p.add_argument("--execute", required=True, action="store_true")
a = p.parse_args()
a.out.mkdir(parents=True)
m = Path("skills/cae-execution-manager/scripts")
batch = "examples/multi.json"
clean = a.out / "clean"
retry = a.out / "retry"
common = ["--prefix", a.prefix, "--execute"]
subprocess.run([sys.executable, m / "run.py", batch, clean, *common], check=True)
cmd = [sys.executable, m / "supervise.py", batch, retry, *common]
proc = subprocess.Popen(cmd + ["--seconds", "20"])
pause = a.out / "retry.pause"
pause.touch()
time.sleep(0.5)
pause.unlink()
if proc.wait() != 75:
    raise ValueError("no time limit stop")
subprocess.run(cmd + ["--recover"], check=True)


def metrics(folder):
    data = json.loads((folder / "batch.json").read_text())
    return {
        name: json.loads((folder / name / job["attempt"] / "metrics.json").read_text())
        for name, job in data.items()
    }


if metrics(clean) != metrics(retry):
    raise ValueError("different metrics")
print(json.dumps(metrics(retry)))
