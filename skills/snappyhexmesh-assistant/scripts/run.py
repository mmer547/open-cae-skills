import argparse
import json
import math
import re
from pathlib import Path

p = argparse.ArgumentParser(
    description="Size surface refinement and write an OpenCFD snappyHexMeshDict for a single closed surface."
)

p.add_argument("surface")
p.add_argument("--inside", type=float, nargs=3, required=True)
for k in ("base", "target"):
    p.add_argument("--" + k, type=float, required=True)
p.add_argument("--cells", type=int, required=True)
p.add_argument("--out", type=Path, required=True)
a = p.parse_args()
if (
    not re.fullmatch(r"[A-Za-z0-9_-]+\.stl", a.surface)
    or min(a.base, a.target, a.cells) <= 0
    or not all(map(math.isfinite, [a.base, a.target, *a.inside]))
):
    p.error("check lengths, point, cap and STL basename")
level = max(0, math.ceil(math.log2(a.base / a.target)))
if level > 20:
    p.error("check units")
s = """FoamFile { version 2.0; format ascii; class dictionary; object snappyHexMeshDict; }
castellatedMesh true;
snap true;
addLayers false;
geometry { SURFACE { type triSurfaceMesh; name body; } }
castellatedMeshControls
{
 maxLocalCells CAP; maxGlobalCells CAP; minRefinementCells 0; nCellsBetweenLevels 3;
 features (); refinementSurfaces { body { level (LEVEL LEVEL); patchInfo { type wall; } } }
 resolveFeatureAngle 30; refinementRegions {}; locationInMesh (POINT);
 allowFreeStandingZoneFaces true;
}
snapControls { nSmoothPatch 3; tolerance 2; nSolveIter 30; nRelaxIter 5; }
addLayersControls { relativeSizes true; layers {}; }
meshQualityControls
{
 maxNonOrtho 65; maxBoundarySkewness 20; maxInternalSkewness 4; maxConcave 80;
 minVol 1e-13; minTetQuality 1e-15; minArea -1; minTwist 0.02;
 minDeterminant 0.001; minFaceWeight 0.02; minVolRatio 0.01;
 minTriangleTwist -1; nSmoothScale 4; errorReduction 0.75;
}
mergeTolerance 1e-6;
"""
with a.out.open("x") as f:
    f.write(
        s.replace("CAP", str(a.cells))
        .replace("LEVEL", str(level))
        .replace("POINT", " ".join(map(str, a.inside)))
        .replace("SURFACE", a.surface)
    )
print(json.dumps(dict(level=level, nominal_spacing=a.base / 2**level)))
