import argparse
import json
import math
import subprocess
from pathlib import Path

p = argparse.ArgumentParser(
    description="Build a 2D Elmer heat conduction benchmark with four triangular elements and fixed edge temperatures."
)

p.add_argument("out", type=Path)
p.add_argument("--execute", action="store_true")
for key in ("length", "height", "hot", "cold", "k"):
    p.add_argument("--" + key, type=float, required=True)
a = p.parse_args()
l, h, T, t, k = a.length, a.height, a.hot, a.cold, a.k
if not all(math.isfinite(x) and x > 0 for x in (l, h, T, t, k)) or T <= t:
    p.error("invalid SI inputs")
a.out.mkdir()
m = a.out / "mesh"
m.mkdir()
(m / "mesh.header").write_text("5 4 4\n2\n202 4\n303 4\n")
(m / "mesh.nodes").write_text(
    f"1 -1 0 0 0\n2 -1 {l} 0 0\n3 -1 {l} {h} 0\n4 -1 0 {h} 0\n5 -1 {l / 2} {h / 2} 0\n"
)
(m / "mesh.elements").write_text(
    "1 1 303 1 2 5\n2 1 303 2 3 5\n3 1 303 3 4 5\n4 1 303 4 1 5\n"
)
(m / "mesh.boundary").write_text(
    "1 1 4 0 202 4 1\n2 2 2 0 202 2 3\n3 3 1 0 202 1 2\n4 3 3 0 202 3 4\n"
)
(a.out / "heat.sif").write_text(f"""Header
 Mesh DB "." "mesh"
End
Simulation
 Coordinate System = Cartesian 2D
 Simulation Type = Steady State
 Steady State Max Iterations = 1
 Output Intervals = 1
End
Body 1
 Target Bodies(1) = 1
 Equation = 1
 Material = 1
End
Material 1
 Heat Conductivity = Real {k}
End
Equation 1
 Active Solvers(2) = 1 2
End
Solver 1
 Equation = Heat Equation
 Procedure = "HeatSolve" "HeatSolver"
 Variable = Temperature
 Variable DOFs = 1
 Linear System Solver = Direct
 Linear System Direct Method = UMFPACK
End
Solver 2
 Exec Solver = After Simulation
 Equation = Result Output
 Procedure = "ResultOutputSolve" "ResultOutputSolver"
 Output File Name = "temperature"
 Vtu Format = Logical True
End
Boundary Condition 1
 Target Boundaries(1) = 1
 Temperature = Real {T}
End
Boundary Condition 2
 Target Boundaries(1) = 2
 Temperature = Real {t}
End
""")
if a.execute:
    subprocess.run(["ElmerSolver", "heat.sif"], cwd=a.out, check=True)
print(
    json.dumps(
        dict(
            reference_flux_W_m2=k * (T - t) / l,
            reference_mid_K=(T + t) / 2,
            executed=a.execute,
        )
    )
)
