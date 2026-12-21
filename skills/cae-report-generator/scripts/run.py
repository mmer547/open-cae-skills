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
p.add_argument("--bundle", action="store_true")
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
body = [
    "<!doctype html><meta charset=utf-8><title>"
    + clean(a.title)
    + "</title><style>body{margin:3em auto;max-width:70em;font:16px system-ui}pre{white-space:pre-wrap}img{max-width:100%}</style>",
    "<h1>" + clean(a.title) + "</h1>",
    "<pre>" + "\n".join(lines[2:]).replace("<", "&lt;").replace(">", "&gt;") + "</pre>",
]
images = []
for i, img in enumerate(a.figure):
    data = img.read_bytes()
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        p.error("expected PNG")
    uri = "data:image/png;base64," + base64.b64encode(data).decode()
    body.append(
        '<figure><img alt="Inspection" src="'
        + uri
        + '"><figcaption>'
        + clean(img.name)
        + "</figcaption></figure>"
    )
    if a.bundle:
        target = a.out.with_name(a.out.stem + "-" + str(i) + ".png")
        images.append((target, data))
        from urllib.parse import quote

        uri = quote(target.name)
    lines.extend(["", "## " + clean(img.name), "", "![Inspection figure](" + uri + ")"])
if a.bundle:
    if a.out.suffix != ".md" or any(
        x.exists() or x.is_symlink()
        for x in [a.out, a.out.with_suffix(".html"), *[t for t, d in images]]
    ):
        p.error("choose a new .md basename")
    for target, data in images:
        with target.open("xb") as file:
            file.write(data)
    with a.out.with_suffix(".html").open("x", encoding="utf8") as file:
        file.write("\n".join(body))
with a.out.open("x", encoding="utf8") as f:
    f.write("\n".join(lines) + "\n")
print(json.dumps(dict(inputs=len(a.inputs), report=str(a.out))))
