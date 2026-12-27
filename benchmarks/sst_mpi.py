"""Generate a 2-rank kOmegaSST cavity for OpenFOAM v2606 restart tests."""

import argparse
import json
import subprocess
import sys
from pathlib import Path

skills = Path(__file__).resolve().parents[1] / "skills"
manager = skills / "cae-execution-manager/scripts/run.py"


def prepare(case, dt):
    subprocess.run([
        sys.executable, skills / "openfoam-case-generator/scripts/run.py", case,
        "--length", "0.1", "--speed", "1", "--nu", "0.0001",
        "--end", str(6 * dt), "--cells", "20",
    ], check=True, stdout=subprocess.DEVNULL)

    def change(name, old, new):
        path = case / "system" / name
        text = path.read_text()
        if old not in text:
            raise ValueError(old)
        path.write_text(text.replace(old, new))

    change("controlDict", "icoFoam", "pimpleFoam")
    with (case / "constant/transportProperties").open("a") as stream:
        stream.write("transportModel Newtonian;\n")
    control = case / "system/controlDict"
    text = control.read_text()
    change("controlDict", text[text.index("deltaT"):text.index("writeFormat")],
           f"deltaT {dt}; writeControl timeStep; writeInterval 1;\n")
    change("fvSolution", "PISO", "PIMPLE")
    change("fvSchemes", "ddtSchemes", "wallDist { method meshWave; }\nddtSchemes")
    change("fvSolution", " U {", ' "(U|UFinal|k|kFinal|omega|omegaFinal)" {')
    change("fvSchemes", "divSchemes {", """divSchemes {
 div(phi,k) Gauss upwind; div(phi,omega) Gauss upwind;
 div((nuEff*dev2(T(grad(U))))) Gauss linear;
""")
    (case / "constant/turbulenceProperties").write_text(
        """FoamFile {version 2.0; format ascii; class dictionary; object turbulenceProperties;}
simulationType RAS;
RAS { RASModel kOmegaSST; turbulence on; printCoeffs on; }
"""
    )
    for field, dimensions, value, wall in [
        ("k", "2 -2", 0.001, "kqRWallFunction"),
        ("omega", "0 -1", 10, "omegaWallFunction"),
        ("nut", "2 -1", 0.0001, "nutkWallFunction"),
    ]:
        (case / "0" / field).write_text(f"""FoamFile {{version 2.0; format ascii; class volScalarField; object {field};}}
dimensions [0 {dimensions} 0 0 0 0];
internalField uniform {value};
boundaryField {{
    lid {{type {wall}; value uniform {value};}}
    walls {{type {wall}; value uniform {value};}}
    frontBack {{type empty;}}
}}
""")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    args.out.mkdir(parents=True)
    prepare(args.out / "input", 0.05)
    limits = dict(speed=2, pressure=5, continuity=0.01, k=1, omega=2000, nut=0.01)
    job = dict(name="sst", case="input", checkpoint=1, retries=3,
               ranks=2, checkpoint_limits=limits)
    batch = args.out / "batch.json"
    batch.write_text(json.dumps(dict(jobs=[job]), indent=2))
    if args.execute:
        subprocess.run([sys.executable, manager, batch, args.out / "run", "--execute"],
                       check=True)
        root = args.out / "run/sst"
        events = [json.loads(x) for x in (root.parent / "events.jsonl").read_text().splitlines()]
        rejected = [e for e in events if e.get("stage") == "checkpoint_rejected"]
        assert rejected and "omega" in rejected[0]["exceeded"]
        assert set(rejected[0]["sst_rejected_roots"]["omega"]) == {"processor0", "processor1"}
        assert any(e.get("stage") == "restart" for e in events)
        state = json.loads((root / "state.json").read_text())
        assert state["status"] == "complete" and float(state["latest_written"]) == 0.3
        catalog = json.loads((root / "checkpoints.json").read_text())
        for t, entries in catalog.items():
            assert len(entries) == 2
            for entry in entries:
                assert {"U", "p", "k", "omega", "nut"} <= entry.keys()
