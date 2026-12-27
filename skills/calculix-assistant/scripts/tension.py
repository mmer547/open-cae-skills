"""An axially subdivided homogeneous C3D8 bar, in mm, N and MPa."""

import math
from dataclasses import dataclass
from typing import Optional


def axial_mesh(length, width, height, elements, element_type="C3D8"):
    """Keep the original end node IDs, including on refined grids."""
    faces = [(1, 4, 8, 5)]
    faces.extend(tuple(range(9 + 4*i, 13 + 4*i)) for i in range(elements - 1))
    faces.append((2, 3, 7, 6))
    corners = ((0, 0), (width, 0), (width, height), (0, height))
    nodes = {}
    for i, face in enumerate(faces):
        x = 0 if i == 0 else length if i == elements else length * (i / elements)
        for node, (y, z) in zip(face, corners):
            nodes[node] = f"{node},{x},{y},{z}"
    lines = ["*NODE", *(nodes[n] for n in sorted(nodes)), f"*ELEMENT,TYPE={element_type},ELSET=ALLVOL"]
    for i, (a, b) in enumerate(zip(faces, faces[1:]), 1):
        ids = [i, a[0], b[0], b[1], a[1], a[3], b[3], b[2], a[2]]
        lines.append(",".join(map(str, ids)))
    for name, ids in (
        ("LEFT", sorted(faces[0])),
        ("RIGHT", sorted(faces[-1])),
        ("BASEY", sorted(n for f in faces for n in (f[0], f[3]))),
        ("BASEZ", sorted(n for f in faces for n in (f[0], f[1]))),
    ):
        lines.append(f"*NSET,NSET={name}")
        for start in range(0, len(ids), 16):
            lines.append(",".join(map(str, ids[start:start + 16])))
    return "\n".join(lines), faces


@dataclass(frozen=True)
class Bar:
    length: float
    width: float
    height: float
    force: float
    young: float
    poisson: float
    yield_stress: Optional[float] = None
    hardening: Optional[float] = None
    elements: int = 1

    @property
    def plastic(self):
        return self.yield_stress is not None

    @property
    def stress(self):
        return self.force / (self.width * self.height)

    def __post_init__(self):
        if type(self.elements) is not int or not 1 <= self.elements <= 100:
            raise ValueError("expected 1 to 100 axial elements")
        if self.plastic != (self.hardening is not None):
            raise ValueError("supply both --yield-stress and --hardening")
        if not -1 < self.poisson < 0.5 or any(
            not (0 < x < math.inf)
            for key, x in vars(self).items()
            if key != "poisson" and x is not None
        ):
            raise ValueError("invalid geometry, material or load")
        if not self.width * self.height or not 0 < self.stress < math.inf:
            raise ValueError("invalid area or stress")
        peak = self.reference(1.0)
        if not 0 < peak["u_mm"] < math.inf:
            raise ValueError("invalid elongation")
        if self.plastic:
            if peak["peeq"] <= 0:
                raise ValueError("peak stress must exceed yield stress")
            if peak["u_mm"] / self.length > 0.01:
                raise ValueError("benchmark limited to 1% total axial strain")
            if not math.isfinite(self.yield_stress + 0.02 * self.hardening):
                raise ValueError("invalid hardening curve")

    def reference(self, time):
        """Unit-duration ramps. The plastic strain stays fixed on unloading."""
        stress = self.stress * (time if time <= 1 else 2 - time)
        plastic = 0.0
        if self.plastic:
            maximum = self.stress * min(time, 1.0)
            plastic = max(0.0, maximum - self.yield_stress) / self.hardening
        values = dict(u_mm=self.length * (stress / self.young + plastic), sxx_MPa=stress)
        if self.plastic:
            values["peeq"] = plastic
        return values

    def model(self, oriented=False):
        mesh, _ = axial_mesh(self.length, self.width, self.height, self.elements)
        material = f"*ELASTIC\n{self.young},{self.poisson}\n"
        if self.plastic:
            material += (
                "*PLASTIC,HARDENING=ISOTROPIC\n"
                f"{self.yield_stress},0.\n{self.yield_stress + 0.02 * self.hardening},0.02\n"
            )
        # Allocate the material orientation table before writing a restart.
        # These axes coincide with the global axes of this isotropic bar.
        section = "*SOLID SECTION,ELSET=ALLVOL,MATERIAL=MAT"
        if oriented:
            material += "*ORIENTATION,NAME=GLOBALXYZ\n1.,0.,0.,0.,1.,0.\n"
            section += ",ORIENTATION=GLOBALXYZ"
        return f"""*HEADING
Uniaxial test
{mesh}
*MATERIAL,NAME=MAT
{material}{section}
*BOUNDARY
LEFT,1,1
BASEY,2,2
BASEZ,3,3
"""

    def step(self, force, save=False, legacy=False):
        control = (
            "*STEP,NLGEOM=NO\n*STATIC\n0.1,1.,1.e-6,0.1"
            if self.plastic
            else "*STEP\n*STATIC"
        )
        global_axes = ",GLOBAL=YES" if self.plastic and not legacy else ""
        output = "" if legacy and save else "*NODE FILE\nU\n"
        if not legacy:
            output += "*EL FILE\nS\n"
        if save:
            output += "*RESTART,WRITE,FREQUENCY=1\n"
        return (
            f"{control}\n*CLOAD\nRIGHT,1,{force / 4}\n"
            f"*NODE PRINT,NSET=RIGHT\nU\n*EL PRINT,ELSET=ALLVOL{global_axes}\nS\n"
            + ("PEEQ\n" if self.plastic else "")
            + output
            + "*END STEP\n"
        )

    def deck(self, steps, *, legacy=False):
        if steps == (2,):
            return "*RESTART,READ,STEP=1\n" + self.step(0.0, legacy=legacy)
        save = self.plastic and steps == (1,)
        deck = self.model(oriented=save and not legacy) + self.step(self.force, save, legacy)
        return deck + (self.step(0.0) if 2 in steps else "")
