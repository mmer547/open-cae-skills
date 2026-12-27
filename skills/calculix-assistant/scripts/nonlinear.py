"""Sliding with Coulomb friction and a finite uniaxial stretch."""

from dataclasses import dataclass
import math

from contact import Contact
from tension import axial_mesh


@dataclass(frozen=True)
class Friction(Contact):
    mu: float
    stick: float
    slide: float

    schema = {
        "displacements": ("u", "ALL", "vx,vy,vz", range(1, 17), None),
        "forces": ("rf", "ALL", "fx,fy,fz", range(1, 17), None),
    }

    def __post_init__(self):
        super().__post_init__()
        if self.mu > 1 or self.slide > self.width * 0.002:
            raise ValueError("expected mu <= 1 and slide <= 0.2% of width")
        if self.slide <= self.reference()["slip_threshold_mm"]:
            raise ValueError("slide must reach the Coulomb limit")

    def reference(self):
        p = self.pressure(self.stroke)
        return dict(peak_reaction_N=p * self.width**2, sliding_ratio=self.mu,
                    slip_threshold_mm=self.mu * p / self.stick)

    def interaction(self):
        return ["*FRICTION", f"{self.mu},{self.stick}", "*NSET,NSET=SLIDER,GENERATE", "9,16,1"]

    def last_move(self):
        return f"SLIDER,1,1,{self.slide}"

    def measure(self, time, fields, failed):
        # Reacting x forces include the entire constrained upper block.
        u, rf = fields["u"], fields["rf"]
        dx = self.slide * max(time - 2, 0)
        approach = (self.gap / 2 * time if time <= 1 else
                    self.gap / 2 + (self.stroke - self.gap / 2) * min(time - 1, 1))
        normal = sum(v[2] for v in rf[:4])
        shear = sum(v[0] for v in rf[8:])
        predicted = self.pressure(approach) * self.width**2
        expected = min(self.stick * dx * self.width**2, self.mu * predicted)
        scale = self.reference()["peak_reaction_N"]
        if abs(normal - predicted) > scale * .005:
            failed.add("normal_force")
        if abs(shear - expected) > self.mu * scale * .005:
            failed.add("tangential_force")
        if any(abs(sum(v[k] for v in rf)) > scale * 1e-5 for k in (0, 2)):
            failed.add("force_balance")
        if (any(abs(v[0] - dx) > self.slide * 1e-5 for v in u[8:]) or
                any(abs(v[2] + approach) > self.stroke * 1e-5 for v in u[12:])):
            failed.add("imposed_motion")
        return dict(slide_mm=dx, normal_N=normal, shear_N=shear, reference_shear_N=expected,
                    ratio=shear / normal if normal > scale * 1e-6 else 0.)

    def summarize(self, rows, failed, partial=False):
        end = rows[-1]
        if abs(end["ratio"] / self.mu - 1) > .005:
            failed.add("sliding_ratio")
        return dict(normal_N=end["normal_N"], shear_N=end["shear_N"], sliding_ratio=end["ratio"])


@dataclass(frozen=True)
class Stretch:
    length: float
    width: float
    young: float
    strain: float
    elements: int

    steps = (1,)
    duration = 1.
    schema = {
        "displacements": ("u", "RIGHT", "vx,vy,vz", (2, 3, 6, 7), 0),
        "forces": ("rf", "RIGHT", "fx,fy,fz", (2, 3, 6, 7), 0),
    }

    def __post_init__(self):
        if (not all(0 < v < math.inf for v in vars(self).values())
                or not .01 <= self.strain <= .5 or not 2 <= self.elements <= 100):
            raise ValueError("expected positive dimensions, strain 0.01–0.5 and 2–100 elements")

    def force(self, t):
        stretch = 1 + t * self.strain
        return self.width**2 * self.young * stretch * (stretch**2 - 1) / 2

    def reference(self):
        return dict(extension_mm=self.strain * self.length, reaction_N=self.force(1))

    def deck(self, stage="full"):
        mesh, _ = axial_mesh(self.length, self.width, self.width, self.elements)
        return f"""*HEADING
Finite extension, St Venant-Kirchhoff material
{mesh}
*MATERIAL,NAME=MAT
*ELASTIC
{self.young},0.
*SOLID SECTION,ELSET=ALLVOL,MATERIAL=MAT
*BOUNDARY
LEFT,1,1
BASEY,2,2
BASEZ,3,3
*STEP,NLGEOM
*STATIC
0.1,1.,1.e-6,0.1
*BOUNDARY
RIGHT,1,1,{self.length*self.strain}
*NODE PRINT,NSET=RIGHT
U
RF
*NODE FILE
U
*EL FILE
S
*END STEP
"""

    def measure(self, time, fields, failed):
        target = self.force(time)
        extension = self.strain * self.length * time
        if any(abs(v - extension) > self.length * self.strain * 1e-5 for v in fields["u"]):
            failed.add("extension")
        if any(abs(4 * v - target) > self.force(1) * 1e-5 for v in fields["rf"]):
            failed.add("reaction")
        return dict(extension_mm=sum(fields["u"]) / 4, reaction_N=sum(fields["rf"]),
                    reference_reaction_N=target)

    def summarize(self, rows, failed, partial=False):
        return rows[-1]
