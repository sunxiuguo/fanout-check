# Check same-step fan-out in PydanticAI

This optional example runs two pagination calls, then checks that three
independent lookups overlap **in the same model step**. It uses PydanticAI
2.78.0 with a local `FunctionModel` and synthetic tool bodies. No provider,
credentials, or exported telemetry are needed.

From the fanout-check repository root, using Python 3.12:

```sh
python3.12 -m venv .venv-pydantic-example
.venv-pydantic-example/bin/python -m pip install -r examples/pydantic-ai-fanout/requirements.txt
.venv-pydantic-example/bin/python examples/pydantic-ai-fanout/run-fanout.py
```

On Windows, use `.venv-pydantic-example\\Scripts\\python.exe` instead.
The separate dependency list does not change fanout-check's core dependencies.
The script runs the CLI against temporary files and exits 0 only when all
three expected outcomes match:

| Scripted case | Expected result |
| --- | --- |
| Three lookups in step 3 execute concurrently | Pass; peak 3 |
| Three lookups in step 3 execute serially | Fail the timing limit; peak 1 |
| One lookup each in steps 3, 4, and 5 | Fail membership in step 3; no timing claim |

The tool bodies group timestamps by public `RunContext.run_id` and
`RunContext.run_step`; timestamps alone cannot establish step membership.
The sample generates unique call IDs per trace. Real collectors need their
own unique IDs and explicit retry handling. This does not test provider
performance, retries, deferred/durable calls, Promptfoo, or OpenTelemetry.
See [PydanticAI #5687](https://github.com/pydantic/pydantic-ai/issues/5687)
for the separate request for exported turn metadata.

## Optional: distinguish an HTTP retry from a tool correction

The example above does not exercise retries. This separate probe runs a real
PydanticAI 2.80.0 agent and OpenAI Python SDK with a local scripted HTTP
transport. One synthetic 503 causes two attempts for the same HTTP request;
a tool correction is sent in a **new** logical model step. The three later
lookups share one explicit tool step. This requires no API key or provider
account; installation downloads the pinned wheels.

From the repository root on Linux x86-64 with CPython 3.12:

```sh
venv_dir=$(mktemp -d)
python3.12 -m venv "$venv_dir"
"$venv_dir/bin/python" -m pip install --index-url https://pypi.org/simple \
  --only-binary :all: -r examples/pydantic-ai-fanout/requirements-retry-linux-py312.txt
PYDANTIC_AI_NO_BANNER=1 PYTHONPATH="$PWD" "$venv_dir/bin/python" -B \
  examples/pydantic-ai-fanout/run-retry-controls.py
```

| Control | Expected |
| --- | --- |
| Scripted 503 followed by success | 6 HTTP attempts in 5 outer requests; retried body unchanged |
| Tool correction | Correction appears only on the next logical request |
| Same-step parallel reads | Pass; peak 3 |
| Non-yielding reads in the same step | Fail timing; peak 1 |
| Move a captured read to an incorrect step | Fail membership even when original timing passes |

This is a local regression fixture, not a production retry policy, a benchmark,
or proof of automatic step attribution in exported traces. The serial control
uses deliberately non-yielding tool bodies; it is not an SDK setting. The
diagnostic network guard is not a general sandbox.
