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
