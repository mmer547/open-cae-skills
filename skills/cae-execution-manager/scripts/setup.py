"""Prepare isolated Linux solver prefixes without privileged installation."""

import argparse
import hashlib
import platform
import shlex
import subprocess
from pathlib import Path

p = argparse.ArgumentParser(description=__doc__)
p.add_argument("out", type=Path)
p.add_argument("--cache", type=Path, required=True)
p.add_argument(
    "--profile", choices=["1912", "2412", "su2", "ccx", "elmer", "all"], default="all"
)
p.add_argument(
    "--probe",
    action="store_true",
    help="check package origins and fail on unreachable files",
)
p.add_argument("--install", action="store_true")
a = p.parse_args()
if platform.system() != "Linux" or platform.machine() != "x86_64":
    p.error("Linux x86_64 only")
paths = {
    "libopenblas": "o/openblas",
    "calculix": "c/calculix-ccx",
    "libcombblas": "c/combblas",
    "libopenfoam": "o/openfoam",
    "openfoam": "o/openfoam",
    "libptscotch": "s/scotch",
    "libscotch": "s/scotch",
    "libspooles": "s/spooles",
    "libscalapack": "s/scalapack",
    "libsuperlu": "s/superlu-dist",
}


def package(name):
    if name.endswith(".conda"):
        return (
            "su2" if name.startswith("su2") else "2412",
            name.split("-")[0],
            "https://conda.anaconda.org/conda-forge/linux-64/",
        )
    if name.startswith("elmer"):
        return (
            "elmer",
            "elmer",
            "https://ppa.launchpadcontent.net/elmer-csc-ubuntu/elmer-csc-ppa/ubuntu/pool/main/e/elmerfem-csc/",
        )
    for prefix, folder in [("libhypre", "h/hypre"), ("libmumps", "m/mumps")]:
        if name.startswith(prefix):
            return (
                "elmer",
                "deps",
                "https://mirrors.edge.kernel.org/ubuntu/pool/universe/" + folder + "/",
            )
    key = next(k for k in paths if name.startswith(k))
    prof = {
        "s/spooles": "ccx",
        "c/calculix-ccx": "ccx",
        "o/openfoam": "1912",
        "o/openblas": "su2",
    }.get(paths[key], "elmer")
    return prof, "deps", "https://deb.debian.org/debian/pool/main/" + paths[key] + "/"


out = a.out.resolve()
if a.install:
    out.mkdir(parents=True)
    a.cache.mkdir(parents=True, exist_ok=True)


def verify(file):
    with file.open("rb") as f:
        h = hashlib.sha256()
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


for entry in (
    (Path(__file__).resolve().parents[3] / "benchmarks/packages.sha256")
    .read_text()
    .splitlines()
):
    expected, name = entry.split()
    prof, folder, url = package(name)
    if a.profile not in ["all", prof]:
        continue
    print(prof, name, flush=True)
    if a.probe:
        subprocess.run(
            ["curl", "-fsSIL", "--max-time", "30", "-o", "/dev/null", url + name],
            check=True,
        )
    if not a.install:
        continue
    archive = a.cache / name
    if not archive.exists():
        tmp = archive.with_suffix(".partial")
        subprocess.run(
            [
                "curl",
                "--fail",
                "--location",
                "--retry",
                "2",
                "--max-time",
                "240",
                "--output",
                tmp,
                url + name,
            ],
            check=True,
        )
        if verify(tmp) != expected:
            p.error("unexpected download " + name)
        tmp.replace(archive)
    if verify(archive) != expected:
        p.error("bad archive " + name)
    if name.endswith(".deb"):
        subprocess.run(["dpkg-deb", "-x", archive, out / folder], check=True)
    else:
        subprocess.run(
            ["micromamba", "package", "extract", archive, out / folder], check=True
        )
if a.install:
    for profile in (
        ["1912", "2412", "ccx", "su2", "elmer"] if a.profile == "all" else [a.profile]
    ):
        env = {
            "PATH": ["deps/usr/bin"],
            "LD_LIBRARY_PATH": [
                "deps/usr/lib",
                "deps/usr/lib/x86_64-linux-gnu",
                "deps/usr/lib/x86_64-linux-gnu/openblas-pthread",
            ],
        }
        if profile == "2412":
            env["PATH"].insert(0, "openfoam/bin")
            env["LD_LIBRARY_PATH"] = [
                "openfoam/lib",
                "openfoam/lib/dummy",
                "metis/lib",
                "libscotch/lib",
                "kahip/lib",
            ] + env["LD_LIBRARY_PATH"]
        if profile == "elmer":
            env["PATH"].insert(0, "elmer/usr/bin")
            env["LD_LIBRARY_PATH"] += ["elmer/usr/lib/elmersolver", "elmer/usr/lib"]
        if profile == "su2":
            env["PATH"].insert(0, "su2/bin")
        with (out / (profile + ".sh")).open("x") as f:
            for key, vals in env.items():
                prefix = shlex.quote(":".join(str(out / v) for v in vals))
                print(
                    "export " + key + "=" + prefix + '"${' + key + ":+:$" + key + '}"',
                    file=f,
                )
            print("export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1", file=f)
            if profile == "elmer":
                print(
                    "export ELMER_HOME=" + shlex.quote(str(out / "elmer/usr")), file=f
                )
            if profile in ["1912", "2412"]:
                project = out / (
                    "openfoam" if profile == "2412" else "deps/usr/share/openfoam"
                )
                print(
                    "export WM_PROJECT_VERSION=v"
                    + profile
                    + " WM_PROJECT_DIR="
                    + shlex.quote(str(project))
                    + " FOAM_ETC="
                    + shlex.quote(str(project / "etc")),
                    file=f,
                )
