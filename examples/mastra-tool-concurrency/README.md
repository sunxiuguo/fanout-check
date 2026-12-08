# Check Mastra tool overlap in application CI

This local fixture runs the public Mastra 1.58.0 agent with a stub model issuing two harmless tool calls in the same step. The fixture registers an unused gated tool; its body must never run. Mastra's default `available` strategy serializes this combination, while the opt-in `called` strategy allows the two ungated calls to overlap. This reproduces the behavior covered by Mastra's own [regression test](https://github.com/mastra-ai/mastra/blob/387c6b7f5a76e34bc3e2a1ec34cd5893abf4dcf4/packages/core/src/agent/__tests__/tool-concurrency-called-strategy.test.ts). It is not a suggestion to change approval policy or a measurement of speedup.

From the repository root, with Node 22.13 or newer and Python 3.10 or newer:

```sh
cd examples/mastra-tool-concurrency
npm ci --ignore-scripts --no-audit --no-fund
sh verify.sh
```

Dependency installation needs the npm registry. The example uses a local model stub, needs no credentials, and disables Mastra telemetry in the test process. Its fetch guard rejects unexpected fetch calls; it is not a network sandbox. It does not test a requested approval. Both synthetic tool bodies finish; the serial control fails a contract requiring peak concurrency 2, and the parallel control passes it. Exact names and completed call count are checked in each run.

Use a single clock origin per invocation and an explicit contract for calls that should overlap. The fixture captures the timings inside the two tool bodies with Node's monotonic clock, not from the model chunks, logs, wall-clock times, or remote traces. It collects no tool payloads in the output. The little shell driver is suitable as a CI step; adapt the contract to your own explicitly grouped tools rather than turning on parallel scheduling globally.

For tools that depend on a producer, see the [staged reads example](../mastra-staged-reads/). It shows why overlap alone can pass even when every dependent read observes stale state.
