"""First longitudinal mode of a fixed-free C3D8 bar, implicit dynamics."""

import math
from dataclasses import dataclass

from tension import axial_mesh


@dataclass(frozen=True)
class Transient:
    length: float
    width: float
    young: float
    density: float
    velocity: float
    elements: int
    samples: int

    steps = (1,)
    schema = {
        "displacements": ("u", "RIGHT", "vx,vy,vz", (2, 3, 6, 7), 0),
        "velocities": ("v", "RIGHT", "vx,vy,vz", (2, 3, 6, 7), 0),
    }

    def __post_init__(self):
        if not all(0 < x < math.inf for x in vars(self).values()):
            raise ValueError("dynamic parameters must be finite and positive")
        if type(self.elements) is not int or not 2 <= self.elements <= 100:
            raise ValueError("expected 2 to 100 axial elements")
        if type(self.samples) is not int or not 20 <= self.samples <= 400:
            raise ValueError("expected 20 to 400 increments per period")
        if not 0 < self.speed < math.inf or self.velocity / self.speed > 0.01:
            raise ValueError("invalid wave speed or strain above 1%")
        if not 0 < self.duration / self.samples < math.inf or not 0 < self.amplitude < math.inf:
            raise ValueError("invalid time step or displacement amplitude")

    @property
    def speed(self):
        return math.sqrt(self.young / self.density)

    @property
    def duration(self):
        return 4 * self.length / self.speed

    @property
    def amplitude(self):
        return self.velocity * self.duration / (2 * math.pi)

    def reference(self):
        return dict(
            wave_speed_mm_s=self.speed,
            period_s=self.duration,
            dt_s=self.duration / self.samples,
            amplitude_mm=self.amplitude,
            velocity_amplitude_mm_s=self.velocity,
        )

    def deck(self, stage="full"):
        if stage != "full" and self.samples % 2:
            raise ValueError("half-period restart requires an even sample count")
        mesh, faces = axial_mesh(self.length, self.width, self.width, self.elements)
        lines = [f"""*HEADING
First axial mode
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
*INITIAL CONDITIONS,TYPE=VELOCITY"""]
        for i, face in enumerate(faces[1:], 1):
            speed = self.velocity * math.sin(math.pi * i / (2 * self.elements))
            for node in face:
                lines.append(f"{node},1,{speed:.12g}")
        if stage == "resume":
            lines = ["*RESTART,READ,STEP=1"]
        span = self.duration if stage == "full" else self.duration / 2
        lines.append(f"""*STEP,INC={self.samples + 1},NLGEOM=NO
*DYNAMIC,DIRECT,ALPHA=0.
{self.duration/self.samples:.12g},{span:.12g}
*NODE PRINT,NSET=RIGHT
U
V
*NODE FILE
U,V""")
        if stage == "save":
            lines.append("*RESTART,WRITE,FREQUENCY=1")
        lines.append("*END STEP")
        return "\n".join(lines) + "\n"

    def measure(self, time, fields, failed):
        phase = 2 * math.pi * time / self.duration
        u = self.amplitude * math.sin(phase)
        v = self.velocity * math.cos(phase)
        eu = max(abs(x - u) for x in fields["u"]) / self.amplitude
        ev = max(abs(x - v) for x in fields["v"]) / self.velocity
        if eu > 0.01:
            failed.add("displacement")
        if ev > 0.01:
            failed.add("velocity")
        return dict(
            tip_mm=sum(fields["u"]) / 4,
            reference_tip_mm=u,
            tip_mm_s=sum(fields["v"]) / 4,
            reference_tip_mm_s=v,
            displacement_error_fraction=eu,
            velocity_error_fraction=ev,
        )

    def summarize(self, rows, failed, partial=False):
        if len(rows) != (self.samples // 2 if partial else self.samples) or any(
            not math.isclose(r["time"], self.duration * i / self.samples, abs_tol=self.duration * 6e-6)
            for i, r in enumerate(rows, 1)
        ):
            raise ValueError("incomplete or irregular time grid")
        return dict(
            peak_sampled_mm=max(abs(r["tip_mm"]) for r in rows),
            max_displacement_error_fraction=max(r["displacement_error_fraction"] for r in rows),
            max_velocity_error_fraction=max(r["velocity_error_fraction"] for r in rows),
            final_tip_mm=rows[-1]["tip_mm"],
            final_velocity_mm_s=rows[-1]["tip_mm_s"],
        )
