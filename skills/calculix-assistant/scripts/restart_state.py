"""Check the non-contact plastic bar's native CalculiX state before reuse."""

import math
import struct
from collections import deque


def records(stream):
    """Little-endian Fortran sequential records, four-byte markers."""
    while True:
        marker = stream.read(4)
        if not marker:
            return
        if len(marker) != 4:
            raise ValueError("truncated restart record")
        size = int.from_bytes(marker, "little")
        if size > 8 * 1024 * 1024:
            raise ValueError("unsupported restart record length")
        data = stream.read(size)
        if len(data) != size or stream.read(4) != marker:
            raise ValueError("invalid restart record")
        yield data


def check_state(path, bar):
    # restartwrite.f for these decks writes stress, strain, xstate, then
    # ctrl, qaold, output, ttime and irstrt. No energy or contact records.
    with path.open("rb") as stream:
        parts = records(stream)
        version = next(parts, b"").rstrip()
        tail = deque(parts, maxlen=8)
    if not version.startswith(b"Version ") or len(tail) != 8:
        raise ValueError("unknown restart format")
    points = 8 * bar.elements
    if (
        len(tail[0]) != 6 * 8 * points
        or len(tail[1]) != 6 * 8 * points
        or len(tail[2]) != 13 * 8 * points
        or len(tail[3]) != 52 * 8
        or len(tail[6]) != 8
        or not math.isclose(struct.unpack("<d", tail[6])[0], 1.0)
    ):
        raise ValueError("missing plastic state (xstate) or unsupported restart layout")
    peeq = bar.reference(1.0)["peeq"]
    expected = (peeq, peeq, -peeq / 2, -peeq / 2, 0, 0, 0)
    for point, state in enumerate(struct.iter_unpack("<13d", tail[2]), 1):
        if not all(map(math.isfinite, state)) or any(
            not math.isclose(actual, ref, rel_tol=1e-5, abs_tol=1e-12)
            for actual, ref in zip(state, expected)
        ):
            raise ValueError(f"inconsistent plastic state at integration point {point}")
    return points
