"""A homogeneous C3D8 bar, in mm, N and MPa."""

import math
from dataclasses import dataclass
from typing import Optional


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

    @property
    def plastic(self):
        return self.yield_stress is not None

    @property
    def stress(self):
        return self.force / (self.width * self.height)

    def __post_init__(self):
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

    def model(self):
        x, y, z = self.length, self.width, self.height
        material = f"*ELASTIC\n{self.young},{self.poisson}\n"
        if self.plastic:
            material += (
                "*PLASTIC,HARDENING=ISOTROPIC\n"
                f"{self.yield_stress},0.\n{self.yield_stress + 0.02 * self.hardening},0.02\n"
            )
        return f"""*HEADING
Uniaxial test
*NODE
1,0,0,0
2,{x},0,0
3,{x},{y},0
4,0,{y},0
5,0,0,{z}
6,{x},0,{z}
7,{x},{y},{z}
8,0,{y},{z}
*ELEMENT,TYPE=C3D8,ELSET=ALLVOL
1,1,2,3,4,5,6,7,8
*NSET,NSET=LEFT
1,4,5,8
*NSET,NSET=RIGHT
2,3,6,7
*NSET,NSET=BASEY
1,2,5,6
*NSET,NSET=BASEZ
1,2,3,4
*MATERIAL,NAME=MAT
{material}*SOLID SECTION,ELSET=ALLVOL,MATERIAL=MAT
*BOUNDARY
LEFT,1,1
BASEY,2,2
BASEZ,3,3
"""

    def step(self, force, save=False):
        control = (
            "*STEP,NLGEOM=NO\n*STATIC\n0.1,1.,1.e-6,0.1"
            if self.plastic
            else "*STEP\n*STATIC"
        )
        return (
            f"{control}\n*CLOAD\nRIGHT,1,{force / 4}\n"
            "*NODE PRINT,NSET=RIGHT\nU\n*EL PRINT,ELSET=ALLVOL\nS\n"
            + ("PEEQ\n" if self.plastic else "")
            + ("*RESTART,WRITE,FREQUENCY=1\n" if save else "")
            + "*END STEP\n"
        )

    def deck(self, steps):
        if steps == (2,):
            return "*RESTART,READ,STEP=1\n" + self.step(0.0)
        save = self.plastic and steps == (1,)
        deck = self.model() + self.step(self.force, save)
        return deck + (self.step(0.0) if 2 in steps else "")
