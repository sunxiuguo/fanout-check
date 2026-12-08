# Check readiness as well as overlap in Mastra

Four readers can overlap and still read the wrong artifact version. This offline application-CI example runs Mastra 1.87.0 with a scripted model and five local tools. It tests the dependency behind [Mastra #24433](https://github.com/mastra-ai/mastra/issues/24433): complete one producer before fanning out dependent reads.

From the repository root, with Node 24 and Python 3.10+:

```sh
cd examples/mastra-staged-reads
npm ci --ignore-scripts --no-audit --no-fund
python3 -B verify.py
```

The installer needs the npm registry. The verifier uses no provider credentials and disables Mastra telemetry. The fixture rejects unexpected fetch calls; it is not a network sandbox.

| Case | Readers seeing the expected version | Reader peak | Overlap-only audit |
| --- | ---: | ---: | --- |
| Producer and readers in one batch | 0/4 | 4 | Pass |
| Same batch, serialized in producer-first order | 4/4 | 1 | Fail |
| One Agent run, two model steps | 4/4 | 4 | Pass |
| Producer reports failure | 0 readers invoked | Not measured | Not run |

The first row is an intentional false green. The fixture asserts the version captured on entry to each reader, plus whether the producer finished before the first reader began. The separate fanout-check contract checks only overlap from monotonic in-tool timestamps. A deterministic rendezvous creates the overlapping negative control; these timings are not a performance benchmark.

In the staged case, [prepareStep](https://mastra.ai/docs/agents/processors#use-the-preparestep-callback) exposes the readers to the second model step only after the synthetic producer has set the expected version. The same run supplies the first tool result to the second step. On producer failure, no readers are offered or invoked. The serial case depends on the scripted model calling the producer first; a concurrency limit is not a dependency declaration.

This tests these registered local tools, not an authorization boundary, provider-executed tools, final answer generation, or mutual exclusion inside a batch. For a known application graph, use Mastra’s [workflow control flow](https://mastra.ai/docs/workflows/control-flow), such as `.then(producer).parallel(readers)`; the [whole workflow can be exposed as one tool](https://mastra.ai/docs/agents/tools#workflows-as-tools). When adapting the check, assert the actual returned artifact version or other application-specific readiness signal, then apply the overlap contract independently.
