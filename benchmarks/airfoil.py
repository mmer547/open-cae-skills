"""Generate a coarse, closed trailing edge NACA 0012 O-grid for SU2 regression."""

import math
import sys
from pathlib import Path


def mesh(path, n=96, layers=28):
    pts = []
    cells = []
    for j in range(layers + 1):
        t = (1.24**j - 1) / (1.24**layers - 1)
        for i in range(n):
            angle = 2 * math.pi * i / n
            x = (1 + math.cos(angle)) / 2
            y = 0.6 * (
                0.2969 * math.sqrt(x)
                - 0.126 * x
                - 0.3516 * x * x
                + 0.2843 * x**3
                - 0.1036 * x**4
            )
            y = math.copysign(y, math.sin(angle))
            pts.append(
                (
                    (1 - t) * x + t * (0.5 + 8 * math.cos(angle)),
                    (1 - t) * y + t * 8 * math.sin(angle),
                )
            )
            k = j * n + i
            h = j * n + (i + 1) % n
            if j < layers:
                cells.append((k, k + n, h + n, h))
    with Path(path).open("x") as f:
        print("NDIME= 2\nNELEM=", len(cells), file=f)
        for i, c in enumerate(cells):
            print(9, *c, i, file=f)
        print("NPOIN=", len(pts), file=f)
        for i, pt in enumerate(pts):
            print(*pt, i, file=f)
        print("NMARK= 2", file=f)
        for tag, b in [("airfoil", 0), ("farfield", layers * n)]:
            print("MARKER_TAG=", tag, "\nMARKER_ELEMS=", n, file=f)
            for i in range(n):
                a, c = i + b, (i + 1) % n + b
                print(3, *((c, a) if b == 0 else (a, c)), file=f)


if __name__ == "__main__":
    mesh(sys.argv[1])
