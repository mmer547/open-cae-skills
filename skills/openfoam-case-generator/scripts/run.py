import argparse
import json
import math
from pathlib import Path

p = argparse.ArgumentParser(
    description="Generate a transient laminar lid-driven cavity for OpenCFD icoFoam."
)
p.add_argument("out", type=Path)
for key in ["length", "speed", "nu", "end"]:
    p.add_argument("--" + key, type=float, required=True)
p.add_argument("--cells", type=int, required=True)
a = p.parse_args()
L, U, nu, N = a.length, a.speed, a.nu, a.cells
if N < 2 or any(x <= 0 or not math.isfinite(x) for x in [L, U, nu, a.end]):
    p.error("positive inputs and at least two cells")
h = L / N
steps = math.ceil(a.end * U / (0.4 * h))
dt = a.end / steps
a.out.mkdir()


def write(name, body, kind="dictionary"):
    f = a.out / name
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


verts = " ".join(
    "(%g %g %g)" % (i * L, j * L, k * h)
    for k in (0, 1)
    for i, j in [(0, 0), (1, 0), (1, 1), (0, 1)]
)
write(
    "system/blockMeshDict",
    f"""scale 1;
vertices ({verts});
blocks (hex (0 1 2 3 4 5 6 7) ({N} {N} 1) simpleGrading (1 1 1));
edges ();
boundary
(
 lid {{ type wall; faces ((3 7 6 2)); }}
 walls {{ type wall; faces ((0 4 7 3) (2 6 5 1) (1 5 4 0)); }}
 frontBack {{ type empty; faces ((0 3 2 1) (4 5 6 7)); }}
);
mergePatchPairs ();""",
)
write(
    "system/controlDict",
    f"""application icoFoam;
startFrom startTime; startTime 0; stopAt endTime; endTime {a.end};
deltaT {dt}; writeControl timeStep; writeInterval {steps};
writeFormat ascii; writePrecision 10; runTimeModifiable false;""",
)
write("constant/transportProperties", f"nu [0 2 -1 0 0 0 0] {nu};")
write(
    "system/fvSchemes",
    """ddtSchemes { default Euler; }
gradSchemes { default Gauss linear; }
divSchemes { default none; div(phi,U) Gauss linear; }
laplacianSchemes { default Gauss linear orthogonal; }
interpolationSchemes { default linear; }
snGradSchemes { default orthogonal; }
fluxRequired { default no; p; }""",
)
write(
    "system/fvSolution",
    """solvers
{
 p { solver PCG; preconditioner DIC; tolerance 1e-07; relTol 0.05; }
 pFinal { $p; relTol 0; }
 U { solver smoothSolver; smoother symGaussSeidel; tolerance 1e-06; relTol 0; }
}
PISO { nCorrectors 2; nNonOrthogonalCorrectors 0; pRefCell 0; pRefValue 0; }""",
)
write(
    "0/U",
    f"""dimensions [0 1 -1 0 0 0 0]; internalField uniform (0 0 0);
boundaryField {{
 lid {{ type fixedValue; value uniform ({U} 0 0); }}
 walls {{ type noSlip; }}
 frontBack {{ type empty; }}
}}""",
    "volVectorField",
)
write(
    "0/p",
    """dimensions [0 2 -2 0 0 0 0]; internalField uniform 0;
boundaryField {
 lid { type zeroGradient; }
 walls { type zeroGradient; }
 frontBack { type empty; }
}""",
    "volScalarField",
)
print(json.dumps(dict(Re=U * L / nu, steps=steps, dt_s=dt, nominal_Co=U * dt / h)))
