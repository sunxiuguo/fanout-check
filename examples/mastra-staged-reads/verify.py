"""Run the real Mastra SDK fixture and its separate overlap-only CLI checks."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def require(condition, context):
    if not condition:
        raise RuntimeError(context)


def main():
    here = Path(__file__).resolve().parent
    repo = here.parent.parent
    env = {key: os.environ[key] for key in
           ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "TMPDIR") if key in os.environ}
    env.update(PYTHONPATH=str(repo), MASTRA_TELEMETRY_DISABLED="true")
    cases = {
        # ready reads, producer first, model steps, overlap exit/peak
        "same-batch": (0, False, 1, 0, 4),
        "serial": (4, True, 1, 1, 1),
        "staged": (4, True, 2, 0, 4),
        "producer-fails": (0, False, 2, None, None),
    }
    with tempfile.TemporaryDirectory() as work:
        trace = Path(work) / "trace.json"
        for mode, expected in cases.items():
            result = subprocess.run(
                ["node", str(here / "fixture.mjs"), mode], cwd=here, env=env,
                capture_output=True, text=True, check=False, timeout=15,
            )
            require(result.returncode == 0, (mode, result.stderr))
            data = json.loads(result.stdout)
            fail = mode == "producer-fails"
            require(data["mode"] == mode, data)
            require(data["producerOK"] is (not fail), data)
            require(data["sawProducerResult"] is (expected[2] == 2), data)
            if fail:
                require(data["trace"]["spans"] == [], data)
                observed = (*[data[k] for k in ("readyReads", "producerFinishedFirst", "modelSteps")], None, None)
            else:
                trace.write_text(json.dumps(data["trace"]), encoding="utf-8")
                audit = subprocess.run(
                    [sys.executable, "-B", "-m", "fanout_check", str(trace),
                     "--contract", str(here / "contract.json"), "--format", "json"],
                    cwd=repo, env=env, capture_output=True, text=True, check=False, timeout=15,
                )
                report = json.loads(audit.stdout)
                require(report["status"] == ("pass" if expected[3] == 0 else "fail"), report)
                metrics = report["groups"][0]["metrics"]
                require(metrics["calls"] == 4, metrics)
                require((metrics["all_overlap_ms"] > 0) is (metrics["peak"] == 4), metrics)
                observed = (data["readyReads"], data["producerFinishedFirst"], data["modelSteps"], audit.returncode, metrics["peak"])
            require(observed == expected, (mode, observed, expected))
            print(json.dumps(dict(zip(("mode", "ready_reads", "producer_finished_first", "model_steps", "overlap_exit", "read_peak"), (mode, *observed)))))


if __name__ == "__main__":
    main()
