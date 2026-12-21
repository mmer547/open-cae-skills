"""Small single-body external-flow benchmark, SI units, x-directed laminar flow."""

import math
import shutil
import subprocess
import sys
from pathlib import Path


def write_case(case, job, root):
    import trimesh

    source = Path(job["stl"])
    surface = trimesh.load_mesh(source, file_type="stl")
    if not surface.is_volume:
        raise ValueError("need a closed outward STL in metres")
    length = max(surface.extents)
    u = job["speed"]
    nu = job["nu"]
    area = job["area"]
    spacing = job["spacing"]
    if min(length, u, nu, area, spacing, job["target"]) <= 0:
        raise ValueError("positive SI values required")
    low = surface.bounds[0] - [3 * length, 2 * length, 2 * length]
    high = surface.bounds[1] + [6 * length, 2 * length, 2 * length]
    n = [math.ceil(v / spacing) for v in high - low]
    if math.prod(n) > job["cap"]:
        raise ValueError("base grid exceeds cap")
    case.mkdir()
    geo = case / "constant/triSurface"
    geo.mkdir(parents=True)
    shutil.copyfile(source, geo / "body.stl")

    def write(name, body, kind="dictionary"):
        f = case / name
        f.parent.mkdir(exist_ok=True)
        f.write_text(
            "FoamFile { version 2.0; format ascii; class "
            + kind
            + "; object "
            + f.name
            + "; }\n"
            + body
            + "\n"
        )

    xyz = [low, high]
    verts = " ".join(
        "(%g %g %g)" % (xyz[i][0], xyz[j][1], xyz[k][2])
        for k in (0, 1)
        for i, j in [(0, 0), (1, 0), (1, 1), (0, 1)]
    )
    write(
        "system/blockMeshDict",
        f"""scale 1; vertices ({verts});
blocks (hex (0 1 2 3 4 5 6 7) ({n[0]} {n[1]} {n[2]}) simpleGrading (1 1 1));
edges (); boundary (
 inlet {{ type patch; faces ((0 4 7 3)); }}
 outlet {{ type patch; faces ((1 2 6 5)); }}
 sides {{ type patch; faces ((0 1 5 4)(3 7 6 2)(0 3 2 1)(4 5 6 7)); }}
); mergePatchPairs ();""",
    )
    write(
        "constant/transportProperties",
        f"transportModel Newtonian; nu [0 2 -1 0 0 0 0] {nu};",
    )
    write("constant/turbulenceProperties", "simulationType laminar;")
    write(
        "0/U",
        f"""dimensions [0 1 -1 0 0 0 0]; internalField uniform ({u} 0 0);
boundaryField {{ inlet {{ type fixedValue; value uniform ({u} 0 0); }} outlet {{ type zeroGradient; }}
sides {{ type slip; }} "body.*" {{ type noSlip; }} }}""",
        "volVectorField",
    )
    write(
        "0/p",
        """dimensions [0 2 -2 0 0 0 0]; internalField uniform 0;
boundaryField { inlet {type zeroGradient;} outlet {type fixedValue; value uniform 0;}
sides {type zeroGradient;} "body.*" {type zeroGradient;} }""",
        "volScalarField",
    )
    write(
        "system/controlDict",
        f"""application simpleFoam;
startFrom startTime; startTime 0; stopAt endTime; endTime {int(job["end"])};
deltaT 1; writeControl timeStep; writeInterval {int(job.get("checkpoint", job["end"]))}; writeFormat ascii;
functions {{ coeff {{ type forceCoeffs; libs ("libforces.so"); patches ("body.*"); rho rhoInf; rhoInf 1;
liftDir (0 0 1); dragDir (1 0 0); CofR (0 0 0); pitchAxis (0 1 0);
magUInf {u}; lRef {length}; Aref {area}; writeControl timeStep; writeInterval 1; }} }}""",
    )
    write(
        "system/fvSchemes",
        """ddtSchemes { default steadyState; }
gradSchemes { default Gauss linear; }
divSchemes { default none; div(phi,U) bounded Gauss upwind; div((nuEff*dev2(T(grad(U))))) Gauss linear; }
laplacianSchemes { default Gauss linear corrected; }
interpolationSchemes { default linear; }
snGradSchemes { default corrected; }
wallDist { method meshWave; }""",
    )
    write(
        "system/fvSolution",
        """solvers {
p {solver GAMG; tolerance 1e-8; relTol 0.05; smoother GaussSeidel;}
U {solver smoothSolver; smoother symGaussSeidel; tolerance 1e-8; relTol 0.05;}
}
SIMPLE { nNonOrthogonalCorrectors 1; }
relaxationFactors { fields { p 0.3; } equations { U 0.7; } }""",
    )
    subprocess.run(
        [
            sys.executable,
            root / "snappyhexmesh-assistant/scripts/run.py",
            "body.stl",
            "--base",
            str(spacing),
            "--target",
            str(job["target"]),
            "--inside",
            *map(str, low + 0.42 * (high - low) / n),
            "--cells",
            str(job["cap"]),
            "--out",
            case / "system/snappyHexMeshDict",
        ],
        check=True,
    )


def transient(case, job):
    dt = job["dt"]
    speed = job["speed"]

    def change(name, old, new):
        path = case / name
        path.write_text(path.read_text().replace(old, new))

    change("system/controlDict", "simpleFoam", "pimpleFoam")
    change("system/controlDict", "deltaT 1;", f"deltaT {dt};")
    change(
        "system/controlDict", f"endTime {job['end']};", f"endTime {job['end'] * dt};"
    )
    change("system/fvSchemes", "steadyState", "Euler")
    change("system/fvSolution", "SIMPLE", "PIMPLE")
    change(
        "system/fvSolution",
        "nNonOrthogonalCorrectors",
        "nOuterCorrectors 1; nCorrectors 2; nNonOrthogonalCorrectors",
    )
    change(
        "system/fvSolution",
        "solvers {",
        """solvers {
pFinal {solver GAMG; tolerance 1e-8; relTol 0; smoother GaussSeidel;}
"(UFinal|k|omega|kFinal|omegaFinal)" {solver smoothSolver; smoother symGaussSeidel; tolerance 1e-8; relTol 0;}""",
    )
    if job.get("sst"):
        change(
            "constant/turbulenceProperties",
            "laminar;",
            "RAS; RAS { RASModel kOmegaSST; turbulence on; printCoeffs on; }",
        )
        change(
            "system/fvSchemes",
            "divSchemes {",
            "divSchemes { div(phi,k) Gauss upwind; div(phi,omega) Gauss upwind;",
        )
        k = 1.5 * (job["intensity"] * speed) ** 2
        omega = k**0.5 / 0.09**0.25 / job["mixing_length"]
        for field, dim, val, wall in [
            ("k", "2 -2", k, "kqRWallFunction"),
            ("omega", "0 -1", omega, "omegaWallFunction"),
            ("nut", "2 -1", k / omega, "nutkWallFunction"),
        ]:
            inlet = "calculated" if field == "nut" else "fixedValue"
            (
                case / "0" / field
            ).write_text(f"""FoamFile {{version 2.0; format ascii; class volScalarField; object {field};}}
dimensions [0 {dim} 0 0 0 0]; internalField uniform {val};
boundaryField {{ inlet {{type {inlet}; value uniform {val};}} outlet {{type zeroGradient;}}
sides {{type zeroGradient;}} "body.*" {{type {wall}; value uniform {val};}} }}
""")
