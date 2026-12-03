#!/bin/sh
set -eu
export MASTRA_TELEMETRY_DISABLED=true
root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
repo_root=$(CDPATH='' cd -- "$root/../.." && pwd)
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT HUP INT TERM
for mode in serial parallel; do
  node "$root/measure.mjs" "$mode" > "$tmp/$mode.json"
  code=0
  PYTHONPATH="$repo_root" python -m fanout_check "$tmp/$mode.json" \
    --contract "$root/contract.json" --format json > "$tmp/$mode-report.json" || code=$?
  python - "$mode" "$code" "$tmp/$mode-report.json" <<'PY'
import json
import sys
from pathlib import Path
mode, code, report = sys.argv[1:]
report = json.loads(Path(report).read_text())
metrics = report["groups"][0]["metrics"]
assert metrics["calls"] == 2
if mode == "serial":
    assert code == "1" and report["status"] == "fail", report
    assert metrics["peak"] == 1 and metrics["all_overlap_ms"] == 0, metrics
    assert len(report["findings"]) == 1
    assert report["findings"][0]["metric"] == "peak"
else:
    assert code == "0" and report["status"] == "pass", report
    assert metrics["peak"] == 2 and metrics["all_overlap_ms"] > 0, metrics
print(json.dumps({"mode": mode, "status": report["status"], "peak": metrics["peak"],
                  "calls": metrics["calls"], "positive_overlap": metrics["all_overlap_ms"] > 0}))
PY
done
