"""Axial eigenfrequencies and cantilever column buckling benchmarks."""

from dataclasses import dataclass
import math

from ccx_results import number, write_history
from tension import axial_mesh


def check_parameters(model):
    if (not all(0 < v < math.inf for v in vars(model).values())
            or not 8 <= model.elements <= 100):
        raise ValueError("expected positive finite inputs and 8–100 axial elements")


@dataclass(frozen=True)
class Frequency:
    length: float
    width: float
    young: float
    density: float
    elements: int

    field = "frequency_Hz"

    def __post_init__(self):
        check_parameters(self)

    def reference(self):
        f = math.sqrt(self.young / self.density) / (4 * self.length)
        return {self.field: [f, 3*f, 5*f]}

    def deck(self, stage="full"):
        mesh, _ = axial_mesh(self.length, self.width, self.width, self.elements)
        return f"""*HEADING
Axial modes of a fixed-free bar
{mesh}
*NSET,NSET=ALL,GENERATE
1,{4*(self.elements+1)},1
*MATERIAL,NAME=MAT
*ELASTIC
{self.young},0.
*DENSITY
{self.density}
*SOLID SECTION,ELSET=ALLVOL,MATERIAL=MAT
*BOUNDARY
ALL,2,3
LEFT,1,1
*STEP
*FREQUENCY
3
*NODE FILE
U
*END STEP
"""


@dataclass(frozen=True)
class Buckling:
    length: float
    width: float
    height: float
    young: float
    elements: int

    field = "critical_load_N"

    def __post_init__(self):
        check_parameters(self)
        if (self.length < 30 * max(self.width, self.height)
                or not 1.05 <= self.height / self.width <= 2):
            raise ValueError("require L >= 30 max(w,h) and 1.05 <= h/w <= 2")

    def reference(self):
        # Both fundamental bending directions precede the next weak-axis mode.
        factor = math.pi**2 * self.young / (4 * self.length**2)
        area = self.width * self.height
        return {self.field: [factor * area * d**2 / 12 for d in (self.width, self.height)]}

    def deck(self, stage="full"):
        mesh, _ = axial_mesh(self.length, self.width, self.height, self.elements, "C3D8I")
        return f"""*HEADING
Cantilever, unit compressive reference load
{mesh}
*MATERIAL,NAME=MAT
*ELASTIC
{self.young},0.
*SOLID SECTION,ELSET=ALLVOL,MATERIAL=MAT
*BOUNDARY
LEFT,1,3
*STEP
*BUCKLE
2
*CLOAD
RIGHT,1,-0.25
*NODE FILE
U
*END STEP
"""


def modes(text, frequency):
    heading = "EIGENVALUEOUTPUT" if frequency else "BUCKLINGFACTOROUTPUT"
    lines = iter(text.splitlines())
    if not any("".join(line.split()) == heading for line in lines):
        raise ValueError("missing eigenvalue table")
    values = []
    for line in lines:
        row = line.split()
        if not row or not row[0].isdigit():
            if values:
                break
            continue
        if int(row[0]) != len(values) + 1 or len(row) != (5 if frequency else 2):
            raise ValueError("invalid mode row")
        if frequency:
            eigenvalue, omega, value, imaginary = map(number, row[1:])
            if (imaginary or omega <= 0 or not math.isclose(omega**2, eigenvalue, rel_tol=2e-6)
                    or not math.isclose(omega, 2 * math.pi * value, rel_tol=2e-6)):
                raise ValueError("inconsistent or complex frequency")
        else:
            value = number(row[1])
        if value <= 0 or (values and value <= values[-1]):
            raise ValueError("expected increasing positive modes")
        values.append(value)
    return values


def evaluate_modes(folder, model):
    values = modes((folder / "test.dat").read_text(), isinstance(model, Frequency))
    refs = model.reference()[model.field]
    if len(values) != len(refs):
        raise ValueError("incomplete or unexpected spectrum")
    rows = []
    for i, (actual, target) in enumerate(zip(values, refs), 1):
        rows.append({"mode": i, model.field: actual, "reference_" + model.field: target,
                     "relative_error": abs(actual / target - 1)})
    write_history(folder, rows)
    error = max(r["relative_error"] for r in rows)
    return dict(status="review" if error > .02 else "within_limits",
                failed_fields=[model.field] if error > .02 else [],
                observed={model.field: values, "max_relative_error": error})
