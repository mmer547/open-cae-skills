"""Read OpenFOAM case layouts or a solver log without running the case."""
import argparse
import csv
import json
import os
from pathlib import Path
import re
from collections import Counter
from contextlib import nullcontext

def cases(root):
    if not root.is_dir():
        raise ValueError("Expected a directory")
    for d, dirs, _ in os.walk(root):
        base = Path(d)
        dirs[:] = sorted(n for n in dirs if not (base/n).is_symlink()
                         and not re.fullmatch(r"processors?\d+.*", n))
        if not ("system" in dirs and ("constant" in dirs or (base/"system/controlDict").is_file())):
            continue
        expected = ["constant", "system/controlDict", "system/fvSchemes", "system/fvSolution"]
        yield dict(case=str(base), initial=[n for n in ("0","0.orig","0.org") if n in dirs],
                   missing=[n for n in expected if not (base/n).exists()],
                   mesh=(base/"constant/polyMesh/boundary").is_file(),
                   geometry=(base/"constant/triSurface").is_dir())
        dirs.clear()

def analyze(path, dest):
    t = ""
    counts = Counter()
    last = {}
    events = []
    pattern = re.compile(r"Solving for\s+([^,]+),\s*Initial residual\s*=\s*([^,]+),\s*Final residual\s*=\s*([^,]+),\s*No Iterations\s+(\d+)", re.I)
    with path.open(errors="replace") as src, (dest.open("x", newline="") if dest else nullcontext()) as out:
        if out:
            w = csv.writer(out)
            w.writerow(["line","time","field","initial","final","iterations"])
        for i,line in enumerate(src,1):
            if m := re.match(r"^\s*Time\s*=\s*(\S+)", line):
                t = m[1]
            if m := pattern.search(line):
                field,a,b,k = (x.strip() for x in m.groups())
                counts[field] += 1
                last[field] = [t,a,b]
                if out:
                    w.writerow([i,t,field,a,b,k])
            if re.search(r"FOAM FATAL|floating point exception(?! trapping enabled)|segmentation fault|\b(?:nan|inf)\b|Failed \d+ mesh checks|Mesh OK|^\s*End\s*$|continuity errors|Courant Number",line,re.I):
                events.append([i,line.strip()[:350]])
                if len(events)>60:
                    del events[20]
    return dict(records=counts,last_time_initial_final=last,selected_events=events)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["cases","log"])
    parser.add_argument("path",type=Path)
    parser.add_argument("--csv",type=Path)
    a = parser.parse_args()
    if a.mode == "cases" and a.csv:
        parser.error("--csv requires log")
    print(json.dumps(list(cases(a.path)) if a.mode=="cases" else analyze(a.path,a.csv),
                     ensure_ascii=False,indent=2))
