"""Numerical restart gates for ASCII incompressible OpenFOAM cases."""

import math
import re

SST = ("k", "omega", "nut")
BASE = {"speed", "pressure", "continuity"}


def validate(limits):
    if (
        not isinstance(limits, dict)
        or set(limits) not in (BASE, BASE.union(SST))
        or any(
            type(x) not in (float, int) or not 0 < x < math.inf
            for x in limits.values()
        )
    ):
        raise ValueError(
            "checkpoint_limits requires positive finite speed, pressure, continuity"
            " and optionally all of k, omega, nut"
        )


def continuity(line):
    match = re.search(
        r"continuity errors\s*:\s*sum local\s*=\s*([^,]+),\s*global\s*=\s*([^,]+)",
        line,
    )
    if not match:
        raise ValueError("unsupported continuity error format")
    values = [abs(float(x)) for x in match.groups()]
    return max(values) if all(map(math.isfinite, values)) else math.inf


def extrema(path, vector=False):
    """Return signed scalar or vector magnitude range and optional list size."""
    text = path.read_text(encoding="ascii")
    text = re.sub(r"/\*.*?\*/|//[^\n]*", "", text, flags=re.S)
    match = re.search(r"\binternalField\s+([^;]+);", text)
    if not match or not re.search(r"\bformat\s+ascii\s*;", text):
        raise ValueError(f"expected ASCII internalField in {path}")
    data = match[1].strip()
    kind = "vector" if vector else "scalar"
    listed = re.fullmatch(
        rf"nonuniform\s+List<{kind}>\s+(\d+)\s*\((.*)\)", data, re.S
    )
    if listed:
        count, body = int(listed[1]), listed[2]
    elif uniform := re.fullmatch(r"uniform\s+(.+)", data, re.S):
        count, body = 1, uniform[1]
    else:
        raise ValueError(f"unsupported internalField in {path}")
    token = r"([^\s()]+)"
    pattern = re.compile(
        r"\s*\(\s*" + r"\s+".join([token] * 3) + r"\s*\)"
        if vector else r"\s*" + token
    )
    offset = 0
    minimum, maximum = math.inf, -math.inf
    for _ in range(count):
        item = pattern.match(body, offset)
        if not item:
            raise ValueError(f"incomplete internalField in {path}")
        offset = item.end()
        value = math.hypot(*map(float, item.groups())) if vector else float(item[1])
        if not math.isfinite(value):
            return -math.inf, math.inf, count if listed else None
        minimum = min(minimum, value)
        maximum = max(maximum, value)
    if not count or body[offset:].strip():
        raise ValueError(f"unexpected internalField length in {path}")
    return minimum, maximum, count if listed else None


def check(roots, t, error, limits, event, sst=False):
    metrics = {}
    minima = {}
    rejected = {}
    if float(t):
        if error is None:
            raise ValueError(f"missing continuity errors at {t}")
        metrics["continuity"] = error
    for root in roots:
        folder = root / t
        _, speed, u_count = extrema(folder / "U", True)
        low, high, p_count = extrema(folder / "p")
        pressure = max(abs(low), abs(high))
        sizes = {u_count, p_count}
        if sst or "k" in limits:
            for field in SST:
                lo, hi, size = extrema(folder / field)
                sizes.add(size)
                minima[field] = min(minima.get(field, math.inf), lo)
                metrics[field] = max(metrics.get(field, -math.inf), hi)
                if (
                    not math.isfinite(hi)
                    or lo < 0
                    or (field == "omega" and lo == 0)
                    or hi > limits.get(field, math.inf)
                ):
                    rejected.setdefault(field, []).append(root.name)
        if len(sizes - {None}) > 1:
            raise ValueError(f"inconsistent field sizes in {folder}")
        metrics["speed"] = max(metrics.get("speed", 0), speed)
        metrics["pressure"] = max(metrics.get("pressure", 0), pressure)
    failed = [k for k, v in metrics.items() if k in rejected or v > limits.get(k, math.inf)]
    if failed or "speed" in metrics:
        event(
            stage="checkpoint_rejected" if failed else "checkpoint_health",
            step=t,
            exceeded=failed,
            **(dict(
                sst_min={k: v if math.isfinite(v) else "nonfinite" for k, v in minima.items()},
                sst_rejected_roots=rejected,
            ) if minima else {}),
            metrics={
                k: v if math.isfinite(v) else "nonfinite" for k, v in metrics.items()
            },
        )
    return not failed
