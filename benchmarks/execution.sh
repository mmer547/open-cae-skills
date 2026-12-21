#!/usr/bin/env bash
set -eu
prefix=$(realpath "$1")
out=$(realpath -m "$2")
mkdir -p "$out"
m=skills/cae-execution-manager/scripts/run.py
(
 source "$prefix/1912.sh"
 python "$m" examples/batch.json "$out/batch" --execute
 python "$m" examples/extend.json "$out/batch" --resume --execute
 python "$m" examples/retry.json "$out/retry" --execute
)
(source "$prefix/2412.sh"; python "$m" examples/external.json "$out/flow" --execute)
python - "$out" <<'PY'
import json, sys
from pathlib import Path
out = Path(sys.argv[1])
batch = json.loads((out/'batch/batch.json').read_text())
assert [j['ranks'] for j in batch.values()] == [1, 2]
assert all(float(j['latest_written']) == .2 for j in batch.values())
events = [json.loads(line) for line in (out/'retry/events.jsonl').read_text().splitlines()]
assert any(e.get('stage') == 'retry' and e['deltaT'] == .001 for e in events)
d = out/'flow/body'
state = json.loads((d/'state.json').read_text())
work = d/state['attempt']
assert json.loads((work/'metrics.json').read_text())['status'] == 'within_limits'
assert (work/'summary.html').is_file()
PY
(
 source "$prefix/1912.sh"
 python "$m" examples/extend.json "$out/batch" --resume --execute
 field="$out/batch/serial/case/0.2/p"
 cp "$field" "$out/original"
 trap 'mv "$out/original" "$field"' EXIT
 echo >> "$field"
 if python "$m" examples/extend.json "$out/batch" --resume --execute 2>"$out/guard.log"; then exit 1; fi
 grep -q 'changed checkpoint' "$out/guard.log"
)
(source "$prefix/1912.sh"; python "$m" examples/extend.json "$out/batch" --resume --execute)
