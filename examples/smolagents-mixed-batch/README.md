# Check a stateful tool and parallel lookups in one smolagents batch

Use this example when two calls to the same stateful tool must commit in model order, but two independent lookups should still overlap. [smolagents #3378](https://github.com/huggingface/smolagents/issues/3378) describes that trade-off. A worker limit or lock alone is not an ordering assertion.

The example runs the released smolagents 1.26.0 `ToolCallingAgent` with two scripted model responses. The first asks for two calls to an in-memory append tool and two independent reads. The second returns the final answer. No provider, credentials, file mutation by tools, or network calls are involved in the probe. The setup step downloads PyPI wheels. The timing spans use one process's monotonic clock, inside the tools. Each occurrence has an explicit synthetic member label (for example `write-1`) rather than treating a repeated tool name as unique. A separate assertion checks the order of successful appends.

| Scenario | Writer peak | Lookup peak | Timing contract | Append order |
| --- | ---: | ---: | --- | --- |
| Native SDK, four workers | 2 | 2 | fails | fails in the controlled interleaving |
| Native SDK, one worker | 1 | 1 | fails | passes |
| Grouped application-side control | 1 | 2 | passes | passes |
| Reversed, serialized control | 1 | 2 | passes | fails |

The two controls are not smolagents configuration options. They illustrate what the test could accept or reject in an application or a future SDK change. A barrier and events force the synthetic interleavings; they don't prove how often a real model will request this batch. This is not a speed benchmark, a claim that reads and writes never overlap, or an ordering guarantee across batches, retries, or processes. Do not use the fixture's expected failures as your production gate: require both timing and the actual commit-order assertion in your own test.

## Run

From the fanout-check checkout root, use CPython 3.12 on Linux x86-64. The optional example lock covers that platform only; it does not change core dependencies. Install into a disposable environment, then run:

```sh
venv_dir=$(mktemp -d)
python3.12 -m venv "$venv_dir"
"$venv_dir/bin/python" -m pip install \
  --index-url https://pypi.org/simple --only-binary :all: --require-hashes \
  -r examples/smolagents-mixed-batch/requirements-linux-py312.lock
HF_HUB_OFFLINE=1 HF_HUB_DISABLE_TELEMETRY=1 PYTHON_DOTENV_DISABLED=1 \
  PYTHONPATH="$PWD" timeout 25 "$venv_dir/bin/python" -O -B \
  examples/smolagents-mixed-batch/probe.py
```

The command prints four JSON rows and exits nonzero if any expected outcome differs. The probe attempts to block Python-level socket operations and child processes as a diagnostic guard; it is not a security sandbox.
