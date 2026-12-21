import argparse
import base64
import hashlib
import html
import json
from pathlib import Path

p = argparse.ArgumentParser(
    description="Generate a traceable Markdown report from one or more JSON outputs."
)

p.add_argument("out", type=Path)
p.add_argument("inputs", nargs="+", type=Path)
p.add_argument("--title", default="CAE results")
p.add_argument("--units", default="See individual inputs")
p.add_argument("--note", action="append", default=[])
p.add_argument("--figure", type=Path, action="append", default=[])
a = p.parse_args()


def clean(s):
    return html.escape(str(s)).replace("\n", " ").replace("|", "&#124;")


lines = [
    "# " + clean(a.title),
    "",
    "Units / 単位: " + clean(a.units),
    "",
    "## Findings / 判定記録",
    "",
    "| Input | Reported status |",
    "| --- | --- |",
]
details = []
for path in a.inputs:
    raw = path.read_bytes()
    data = json.loads(raw)
    status = (
        data.get("status", "not evaluated")
        if isinstance(data, dict)
        else "not evaluated"
    )
    lines.append("| " + clean(path.name) + " | " + clean(status) + " |")
    details += [
        "",
        "## " + clean(path.name),
        "",
        "SHA-256: " + hashlib.sha256(raw).hexdigest(),
        "",
        "~~~json",
        json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False),
        "~~~",
    ]
lines += (
    [
        "",
        "## Assumptions and limits / 前提と限界",
        "",
        "- Reported flags do not certify physical validity.",
    ]
    + ["- " + clean(s) for s in a.note]
    + details
)
for img in a.figure:
    data = img.read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        p.error("expected PNG")
    lines.extend(
        [
            "",
            "## " + clean(img.name),
            "",
            "![Inspection figure](data:image/png;base64,"
            + base64.b64encode(data).decode()
            + ")",
        ]
    )
with a.out.open("x", encoding="utf8") as f:
    f.write("\n".join(lines) + "\n")
print(json.dumps(dict(inputs=len(a.inputs), report=str(a.out))))
