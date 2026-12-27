"""Read-only screening of an existing CalculiX input and optional solver records."""

import argparse
import json
import math
from pathlib import Path, PureWindowsPath
import re

from ccx_results import number

NODES = {
    "C3D4": 4, "C3D6": 6, "C3D8": 8, "C3D8I": 8, "C3D8R": 8,
    "C3D10": 10, "C3D15": 15, "C3D20": 20, "C3D20R": 20,
    "S3": 3, "S4": 4, "S4R": 4, "S6": 6, "S8": 8, "S8R": 8,
    "B31": 2, "B32": 3, "B32R": 3, "T3D2": 2, "T3D3": 3,
}
PROCEDURES = {"STATIC", "DYNAMIC", "FREQUENCY", "BUCKLE"}
REQUIRE_DATA = {"NODE", "ELEMENT", "ELASTIC", "DENSITY", "CONTACT PAIR", "SURFACE",
                "FREQUENCY", "BUCKLE", "FRICTION", "PLASTIC"}
PASSIVE = {
    "HEADING", "PLASTIC", "NODE FILE", "EL FILE", "SURFACE BEHAVIOR",
    "FRICTION", "OUTPUT", "NODE OUTPUT", "ELEMENT OUTPUT",
}


def positive(value):
    if not re.fullmatch(r"[0-9]{1,10}", value) or int(value) == 0:
        raise ValueError("ID must be a positive integer")
    return int(value)


def keyword(line):
    key, *params = line[1:].split(",")
    options = {}
    for p in params:
        name, _, value = p.partition("=")
        options[name.strip().upper()] = value.strip().strip('"')
    return " ".join(key.upper().split()), options


class Inspection:
    def __init__(self, path):
        self.root = path.parent
        self.start = (path.name, 1)
        self.issues = []
        self.counts = dict(error=0, warning=0)
        self.budget = 32 << 20
        self.files = 0
        self.ids = {"NSET": set(), "ELSET": set()}
        self.names = {k: set() for k in ["NSET", "ELSET", "MATERIAL", "SURFACE",
                                         "INTERACTION", "AMPLITUDE"]}
        self.refs = []
        self.sections = []
        self.densities = set()
        self.material = None
        self.step = self.procedure = None
        self.procedures = []
        self.duration = None
        self.restart = False
        self.stats = {}

    def issue(self, loc, code, detail, level="error"):
        self.counts[level] += 1
        if len(self.issues) < 100:
            self.issues.append(dict(level=level, file=loc[0], line=loc[1],
                                    code=code, detail=detail))

    def lines(self, path, chain=()):
        self.files += 1
        if self.files > 512 or len(chain) > 16 or not path.is_file():
            raise ValueError("missing regular file or include limit exceeded")
        if path in chain:
            raise ValueError("recursive include")
        self.budget -= path.stat().st_size
        if self.budget < 0:
            raise ValueError("expanded input exceeds 32 MiB")
        name = path.relative_to(self.root).as_posix()
        with path.open(encoding="utf-8-sig") as stream:
            for i, raw in enumerate(stream, 1):
                loc = (name, i)
                line = raw.strip()
                if not line or line.startswith("**"):
                    continue
                if len(line) > 8192:
                    self.issue(loc, "line_limit", "input record exceeds 8192 characters")
                    continue
                if line.startswith("*") and keyword(line)[0] == "INCLUDE":
                    value = keyword(line)[1].get("INPUT", "")
                    try:
                        rel = PureWindowsPath(value)
                        if not value or rel.anchor or ".." in rel.parts or ":" in value:
                            raise ValueError("expected relative INPUT under the main INP directory")
                        target = self.root.joinpath(*rel.parts).resolve()
                        if not target.is_relative_to(self.root):
                            raise ValueError("include escapes main INP directory")
                        yield from self.lines(target, chain + (path,))
                    except (OSError, ValueError, RuntimeError) as exc:
                        self.issue(loc, "include", str(exc))
                else:
                    yield loc, line

    def reference(self, kind, value, loc):
        if not value:
            self.issue(loc, "missing_parameter", kind)
        elif kind in self.ids and re.fullmatch(r"[0-9]{1,10}", value) and int(value) in self.ids[kind]:
            return
        else:
            self.refs.append((kind, value.upper(), loc))

    def header(self, key, opts, loc):
        if "INPUT" in opts:
            self.issue(loc, "external_input", f"unchecked INPUT for *{key}", "warning")
        if "AMPLITUDE" in opts:
            self.reference("AMPLITUDE", opts["AMPLITUDE"], loc)
        if key in ("NODE", "ELEMENT", "NSET", "ELSET"):
            kind = "NSET" if key in ("NODE", "NSET") else "ELSET"
            if opts.get(kind):
                self.names[kind].add(opts[kind].upper())
            elif key == kind:
                self.issue(loc, "missing_parameter", key)
            if key == "ELEMENT" and opts.get("TYPE", "").upper() not in NODES:
                self.issue(loc, "unsupported_element", opts.get("TYPE", ""), "warning")
        elif key in ("MATERIAL", "SURFACE", "SURFACE INTERACTION", "AMPLITUDE"):
            kind = "INTERACTION" if key == "SURFACE INTERACTION" else key
            name = opts.get("NAME", "").upper()
            if not name:
                self.issue(loc, "missing_parameter", key + " NAME")
            if name in self.names[kind]:
                self.issue(loc, "duplicate_name", kind + " " + name)
            self.names[kind].add(name)
            if key == "MATERIAL":
                self.material = name
        elif key in ("SOLID SECTION", "BEAM SECTION", "SHELL SECTION"):
            for kind in ("ELSET", "MATERIAL"):
                self.reference(kind, opts.get(kind), loc)
            self.sections.append((opts.get("MATERIAL", "").upper(), loc))
        elif key in ("NODE PRINT", "EL PRINT"):
            kind = "NSET" if key == "NODE PRINT" else "ELSET"
            self.reference(kind, opts.get(kind), loc)
        elif key == "CONTACT PAIR":
            self.reference("INTERACTION", opts.get("INTERACTION"), loc)
        elif key == "STEP":
            if self.step:
                self.issue(loc, "nested_step", "missing *END STEP")
            self.step, self.procedure = loc, None
        elif key in PROCEDURES:
            if not self.step or self.procedure:
                self.issue(loc, "procedure_position", key)
            self.procedure = key
            self.procedures.append(key)
            self.duration = 1. if key == "STATIC" else None
        elif key == "END STEP":
            if not self.step:
                self.issue(loc, "unmatched_end", key)
            elif not self.procedure:
                self.issue(self.step, "missing_or_unknown_procedure", "check *STEP", "warning")
            self.step = None
        elif key == "RESTART":
            if "READ" in opts:
                self.restart = True
                self.issue(loc, "external_state", "references from .rin cannot be checked", "warning")
        elif key == "ELASTIC" and opts.get("TYPE", "ISO").upper() not in ("ISO", "ISOTROPIC"):
            self.issue(loc, "unsupported_elastic", opts["TYPE"], "warning")
        elif key not in PASSIVE | {"ELASTIC", "DENSITY", "BOUNDARY", "CLOAD",
                                     "DLOAD", "INITIAL CONDITIONS"}:
            self.issue(loc, "unsupported_keyword", key, "warning")

    def data(self, key, opts, row, loc):
        if key in ("NODE", "ELEMENT"):
            kind = "NSET" if key == "NODE" else "ELSET"
            item = positive(row[0])
            if item in self.ids[kind]:
                self.issue(loc, "duplicate_" + key.lower(), str(item))
            self.ids[kind].add(item)
            if key == "NODE":
                if not 2 <= len(row) <= 4:
                    raise ValueError("expected ID and up to three coordinates")
                for v in row[1:]:
                    number(v or "0")
            else:
                count = NODES.get(opts.get("TYPE", "").upper())
                if count and len(row) != count + 1:
                    self.issue(loc, "connectivity_size", f"element {item} expects {count} nodes")
                nodes = [positive(x) for x in row[1:]]
                if len(set(nodes)) != len(nodes):
                    self.issue(loc, "repeated_node", f"element {item}")
                for node in nodes:
                    self.reference("NSET", str(node), loc)
        elif key in ("NSET", "ELSET"):
            if "GENERATE" in opts:
                if len(row) not in (2, 3):
                    raise ValueError("GENERATE needs first, last, optional increment")
                a, b, step = map(positive, row if len(row) == 3 else row + ["1"])
                if b < a or (b - a) % step:
                    raise ValueError("invalid GENERATE range")
                self.refs.append((key, range(a, b + 1, step), loc))
            else:
                for x in row:
                    self.reference(key, x, loc)
        elif key == "ELASTIC" and opts.get("TYPE", "ISO").upper() in ("ISO", "ISOTROPIC"):
            if not self.material or number(row[0]) <= 0 or not -1 < number(row[1]) < .5:
                raise ValueError("check *MATERIAL, E > 0 and -1 < nu < 0.5")
        elif key == "DENSITY":
            if not self.material or number(row[0]) <= 0:
                raise ValueError("expected positive density under *MATERIAL")
            self.densities.add(self.material)
        elif key in ("STATIC", "DYNAMIC"):
            if row[0] and number(row[0]) < 0:
                raise ValueError("negative initial increment")
            if len(row) >= 2 and row[1]:
                self.duration = number(row[1])
                if self.duration <= 0:
                    raise ValueError("expected positive step duration")
        elif key in ("FREQUENCY", "BUCKLE"):
            positive(row[0])
        elif key == "FRICTION":
            if number(row[0]) < 0 or (len(row) > 1 and number(row[1]) <= 0):
                raise ValueError("check friction coefficient and stick slope")
        elif key == "INITIAL CONDITIONS":
            kind = opts.get("TYPE", "").upper().replace(" ", "")
            if kind in ("STRESS", "PLASTICSTRAIN"):
                self.reference("ELSET", str(positive(row[0])), loc)
                positive(row[1])
            elif kind in ("TEMPERATURE", "VELOCITY", "DISPLACEMENT"):
                self.reference("NSET", row[0], loc)
            else:
                self.issue(loc, "unsupported_initial_condition", kind, "warning")
        elif key in ("BOUNDARY", "CLOAD"):
            self.reference("NSET", row[0], loc)
            first = positive(row[1])
            if key == "BOUNDARY" and len(row) >= 3 and row[2] and positive(row[2]) < first:
                raise ValueError("reversed DOF range")
            if key == "CLOAD" or len(row) >= 4:
                number(row[2 if key == "CLOAD" else 3])
        elif key == "SURFACE":
            self.reference("NSET" if opts.get("TYPE", "").upper() == "NODE" else "ELSET", row[0], loc)
        elif key == "DLOAD":
            self.reference("ELSET", row[0], loc)
        elif key == "CONTACT PAIR":
            self.reference("SURFACE", row[0], loc)
            self.reference("SURFACE", row[1], loc)

    def check(self, path):
        key, opts, pending = None, {}, []
        required = None
        for loc, line in self.lines(path):
            if len(self.refs) > 2_000_000:
                raise ValueError("too many unresolved input references")
            if line.startswith("*"):
                if required:
                    self.issue(required, "missing_data", key)
                if pending:
                    self.issue(origin, "continuation", "incomplete element")
                    pending = []
                key, opts = keyword(line)
                required = loc if key in REQUIRE_DATA and "INPUT" not in opts else None
                self.header(key, opts, loc)
                continue
            required = None
            if key is None:
                self.issue(loc, "orphan_data", "data before any keyword")
                continue
            row = [v.strip() for v in line.rstrip(",").split(",")]
            if key == "ELEMENT":
                if not pending:
                    origin = loc
                pending.extend(row)
                if line.endswith(",") and len(pending) < NODES.get(opts.get("TYPE", "").upper(), 0) + 1:
                    continue
                loc, row, pending = origin, pending, []
            try:
                self.data(key, opts, row, loc)
            except (ValueError, IndexError) as exc:
                self.issue(loc, "invalid_data", f"*{key} {exc}")
        if pending:
            self.issue(origin, "continuation", "incomplete element")
        if required:
            self.issue(required, "missing_data", key)
        if self.step:
            self.issue(self.step, "unclosed_step", "missing *END STEP")
        if not self.procedures:
            self.issue(self.start, "no_known_analysis", "check for partial deck", "warning")
        if self.restart:
            return
        for kind, code in (("NSET", "no_nodes"), ("ELSET", "no_elements")):
            if not self.ids[kind]:
                self.issue(self.start, code, "check mesh definitions", "warning")
        if not self.sections:
            self.issue(self.start, "no_section", "check section assignments", "warning")
        if {"DYNAMIC", "FREQUENCY"}.intersection(self.procedures):
            for material, loc in self.sections:
                if material not in self.densities:
                    self.issue(loc, "missing_density", material, "warning")
        remaining = 2_000_000
        for kind, value, loc in self.refs:
            if isinstance(value, range):
                remaining -= len(value)
                if remaining < 0:
                    self.issue(loc, "range_limit", "GENERATE check truncated", "warning")
                    continue
                value = next((str(i) for i in value if i not in self.ids[kind]), None)
                if not value:
                    continue
            if kind in self.ids and value.isdecimal():
                if len(value) > 10 or int(value) not in self.ids[kind]:
                    self.issue(loc, "undefined_node" if kind == "NSET" else "undefined_element", value)
            elif value not in self.names[kind]:
                self.issue(loc, "undefined_" + kind.lower(), value)

    def log(self, path):
        done = False
        patterns = [
            (r"zero pivot|singular matrix|matrix is singular", "singular", "check restraints and connectivity"),
            (r"too many cutbacks|increment size smaller|time increment required is less|too many iterations",
             "nonconvergence", "check last accepted increment, contact and load size"),
            (r"\*ERROR\b|segmentation fault|forrtl: severe", "solver_error", "inspect adjacent solver messages"),
            (r"\*WARNING\b", "solver_warning", "inspect warning"),
        ]
        with path.open(encoding="utf-8", errors="replace") as stream:
            for i, line in enumerate(stream, 1):
                done |= "Job finished" in line
                for pattern, code, hint in patterns:
                    if re.search(pattern, line, re.I):
                        self.issue((path.name, i), code, f"{line.strip()[:180]} ({hint})",
                                   "warning" if code == "solver_warning" else "error")
                        break
        self.stats["job_finished"] = done
        if not done:
            self.issue((path.name, None), "unfinished", "missing Job finished", "warning")

    def sta(self, path):
        last, accepted, retries = None, 0, 0
        retry_pending = False
        with path.open(encoding="utf-8-sig", errors="replace") as stream:
            for i, line in enumerate(stream, 1):
                parts = line.split()
                if not parts or parts[0] in ("SUMMARY", "STEP"):
                    continue
                try:
                    step, inc, attempt, iterations, total, local, size = parts
                    if not re.fullmatch(r"[1-9]\d*U?", attempt):
                        raise ValueError("invalid attempt")
                    step, inc = positive(step), positive(inc)
                    total, local, size = map(number, (total, local, size))
                    if not iterations.isdecimal() or min(total, local, size) < 0:
                        raise ValueError("invalid iteration count or negative time")
                    retry_pending = attempt.endswith("U")
                    if retry_pending:
                        retries += 1
                    else:
                        if last and (step, inc) <= (last["step"], last["increment"]):
                            self.issue((path.name, i), "sta_order", "non-increasing increment", "warning")
                        last = dict(step=step, increment=inc, total_time=total, step_time=local)
                        accepted += 1
                except ValueError as exc:
                    self.issue((path.name, i), "invalid_sta", str(exc))
        self.stats.update(accepted=accepted, unsuccessful=retries, last_accepted=last)
        if self.procedures and set(self.procedures) <= {"FREQUENCY", "BUCKLE"}:
            return  # eigensolvers may write only the .sta headings
        if (not last or retry_pending or (not self.restart and
                (last["step"] != len(self.procedures) or
                 (self.duration and not math.isclose(last["step_time"], self.duration, rel_tol=1e-5))))):
            self.issue((path.name, None), "incomplete_sta", "check final step and log", "warning")


def inspect(path, log=None, sta=None):
    path = path.resolve()
    run = Inspection(path)
    run.check(path)
    if log:
        run.log(log)
    if sta:
        run.sta(sta)
    status = "invalid" if run.counts["error"] else "review" if run.issues else "screened"
    return dict(status=status, nodes=len(run.ids["NSET"]), elements=len(run.ids["ELSET"]),
                procedures=run.procedures, solver=run.stats, counts=run.counts, issues=run.issues,
                omitted=sum(run.counts.values()) - len(run.issues))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("inp", type=Path)
    parser.add_argument("--log", type=Path)
    parser.add_argument("--sta", type=Path)
    args = parser.parse_args()
    try:
        result = inspect(args.inp, args.log, args.sta)
    except (ValueError, OSError, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, allow_nan=False))
    raise SystemExit(0 if result["status"] == "screened" else 1)
