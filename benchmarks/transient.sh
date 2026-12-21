#!/bin/bash
set -eu
source "$1/2412.sh"
python skills/cae-execution-manager/scripts/run.py examples/transient.json "$2" --execute
python - "$2" <<'PY'
import json,sys,math
from pathlib import Path
folder=Path(sys.argv[1])/'body'
state=json.loads((folder/'state.json').read_text())
data=json.loads((folder/state['attempt']/'metrics.json').read_text())
for field,ref in [('Cd',2.873153),('Cl',.9914971)]:
    print(field,data[field],ref)
    if not math.isclose(data[field],ref,rel_tol=.001):raise SystemExit(1)
PY
