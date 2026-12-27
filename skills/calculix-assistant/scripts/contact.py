"""Frictionless face-to-face penalty contact between two elastic blocks."""

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class Contact:
    width: float
    height: float
    young: float
    gap: float
    stroke: float
    penalty: float

    steps = (1, 2, 3)
    duration = 1.0
    schema = {
        "displacements": ("u", "ALL", "vx,vy,vz", range(1, 17), 2),
        "forces": ("rf", "ALL", "fx,fy,fz", range(1, 17), 2),
    }

    def __post_init__(self):
        if not all(0 < x < math.inf for x in vars(self).values()):
            raise ValueError("contact parameters must be finite and positive")
        if not self.gap < self.stroke:
            raise ValueError("stroke must close the initial gap")
        if self.pressure(self.stroke) / self.young > 0.01:
            raise ValueError("block compression exceeds the 1% small-strain limit")
        if not 0 < self.reference()["peak_reaction_N"] < math.inf:
            raise ValueError("invalid reaction")

    def pressure(self, approach):
        compliance = 2 * self.height / self.young + 1 / self.penalty
        return max(0.0, approach - self.gap) / compliance

    def reference(self):
        p = self.pressure(self.stroke)
        return dict(
            peak_reaction_N=p * self.width**2,
            peak_overclosure_mm=p / self.penalty,
            final_gap_mm=self.gap,
        )

    def geometry(self):
        w, h = self.width, self.height
        lines = ["*HEADING", "Compression of two blocks", "*NODE,NSET=ALL"]
        for i, z in enumerate([0, h, h + self.gap, 2 * h + self.gap]):
            for j, (x, y) in enumerate([(0, 0), (w, 0), (w, w), (0, w)], 1):
                lines.append(f"{4*i+j},{x},{y},{z}")
        lines.append(f"""*ELEMENT,TYPE=C3D8,ELSET=SOLID
1,1,2,3,4,5,6,7,8
2,9,10,11,12,13,14,15,16
*NSET,NSET=BASE
1,2,3,4
*NSET,NSET=TOP
13,14,15,16
*MATERIAL,NAME=MAT
*ELASTIC
{self.young},0.
*SOLID SECTION,ELSET=SOLID,MATERIAL=MAT
*SURFACE,NAME=LOWER
1,S2
*SURFACE,NAME=UPPER
2,S1
*SURFACE INTERACTION,NAME=LINEAR
*SURFACE BEHAVIOR,PRESSURE-OVERCLOSURE=LINEAR
{self.penalty}""")
        return lines

    def interaction(self):
        return []

    def last_move(self):
        return "TOP,3,3,0.0"

    def deck(self, stage="full"):
        lines = self.geometry()
        lines.extend(self.interaction())
        lines.append("""*CONTACT PAIR,INTERACTION=LINEAR,TYPE=SURFACE TO SURFACE
UPPER,LOWER
*BOUNDARY
ALL,1,2
BASE,3,3""")
        # Keep the surfaces apart throughout the initialization step.
        moves = [f"TOP,3,3,{-self.gap/2}", f"TOP,3,3,{-self.stroke}", self.last_move()]
        if stage == "save":
            moves = moves[:2]
        if stage == "resume":
            lines = ["*RESTART,READ,STEP=2"]
            moves = moves[2:]
        for i, move in enumerate(moves):
            lines.append(f"""*STEP,NLGEOM=NO
*STATIC
0.1,1.,1.e-6,0.1
*BOUNDARY
{move}
*NODE PRINT,NSET=ALL
U
RF
*NODE FILE
U,RF""")
            if stage == "save" and i == 1:
                lines.append("*RESTART,WRITE,FREQUENCY=1")
            lines.append("*END STEP")
        return "\n".join(lines) + "\n"

    def measure(self, time, fields, failed):
        u, rf = fields["u"], fields["rf"]
        if time <= 1:
            approach = self.gap / 2 * time
        elif time <= 2:
            approach = self.gap / 2 + (self.stroke - self.gap / 2) * (time - 1)
        else:
            approach = self.stroke * (3 - time)
        p = self.pressure(approach)
        reaction = p * self.width**2
        gap = max(0.0, self.gap - approach) - p / self.penalty
        # All four pairs have matching in-plane coordinates.
        gaps = [self.gap + u[i + 4] - u[i] for i in range(4, 8)]
        bottom, top = sum(rf[:4]), sum(rf[12:])
        tol_f = self.reference()["peak_reaction_N"] * 1e-5
        tol_u = self.stroke * 1e-5
        if max(abs(v - gap) for v in gaps) > tol_u:
            failed.add("gap")
        if max(abs(v) for v in u[:4]) > tol_u or max(abs(v + approach) for v in u[12:]) > tol_u:
            failed.add("stroke")
        if abs(bottom + top) > tol_f:
            failed.add("force_balance")
        if abs(bottom - reaction) > tol_f or abs(top + reaction) > tol_f:
            failed.add("reaction")
        return dict(
            approach_mm=approach,
            gap_mm=sum(gaps) / 4,
            reference_gap_mm=gap,
            base_N=bottom,
            top_N=top,
            reference_base_N=reaction,
            imbalance_N=abs(bottom + top),
            closed=bottom > tol_f,
        )

    def summarize(self, rows, failed, partial=False):
        peak = max(rows, key=lambda r: r["base_N"])
        if rows[0]["closed"] or not peak["closed"] or rows[-1]["closed"] != partial:
            failed.add("contact_cycle")
        return dict(
            peak_reaction_N=peak["base_N"],
            peak_overclosure_mm=-min(r["gap_mm"] for r in rows),
            max_imbalance_N=max(r["imbalance_N"] for r in rows),
            closed_increments=sum(r["closed"] for r in rows),
            final_gap_mm=rows[-1]["gap_mm"],
        )
