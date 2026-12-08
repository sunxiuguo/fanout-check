import assert from 'node:assert/strict';
import { Agent } from '@mastra/core/agent';
import { createTool } from '@mastra/core/tools';
import { z } from 'zod/v4';

const readers = ['read1', 'read2', 'read3', 'read4'];
const modes = ['same-batch', 'serial', 'staged', 'producer-fails'];
const mode = process.argv[2];
assert(modes.includes(mode), 'Choose same-batch, serial, staged, or producer-fails.');
globalThis.fetch = async () => assert.fail('Unexpected network call in the fixture.');

const staged = mode === 'staged' || mode === 'producer-fails';
const failProducer = mode === 'producer-fails';
const shared = { version: 'not-ready' };
const expectedVersion = 'fixture-v1';
const clockOrigin = process.hrtime.bigint();
const now = () => Number(process.hrtime.bigint() - clockOrigin);
const spans = [];
const observed = [];
const activeByStep = [];
let released;
const allReadersEntered = new Promise(resolve => { released = resolve; });
async function rendezvous() {
  let timer;
  try {
    await Promise.race([
      allReadersEntered,
      new Promise((_, reject) => { timer = setTimeout(() => reject(new Error('Readers did not overlap.')), 2000); }),
    ]);
  } finally {
    clearTimeout(timer);
  }
}
const tools = Object.fromEntries(['produce', ...readers].map(name => [
  name,
  createTool({
    id: name,
    description: 'Synthetic ' + name,
    inputSchema: z.object({}),
    execute: async () => {
      const start_ns = now();
      if (name === 'produce') {
        if (mode === 'same-batch') await rendezvous();
        if (!failProducer) shared.version = expectedVersion;
        spans.push({ id: name, name, group: 'producer', start_ns, end_ns: now(), status: failProducer ? 'error' : 'ok' });
        return { fixtureOutput: 'producer-result', ok: !failProducer };
      }
      const versionRead = shared.version;
      observed.push(versionRead);
      if (observed.length === readers.length) released();
      if (mode !== 'serial') await rendezvous();
      spans.push({ id: name, name, group: 'reads', start_ns, end_ns: now(), status: 'ok' });
      return { version: versionRead };
    },
  }),
]));

let modelSteps = 0;
let sawProducerResult = false;
const model = {
  specificationVersion: 'v2',
  provider: 'local-fixture',
  modelId: 'local-stub',
  supportedUrls: {},
  doGenerate: async () => assert.fail('Only streaming is tested.'),
  doStream: async ({ prompt }) => {
    const step = ++modelSteps;
    assert(step <= (staged ? 2 : 1), 'Unexpected model step.');
    if (step === 2) {
      const producerResults = prompt.filter(message => message.role === 'tool')
        .flatMap(message => message.content)
        .filter(part => part.type === 'tool-result' && part.toolName === 'produce');
      assert.equal(producerResults.length, 1);
      assert.equal(producerResults[0].toolCallId, 'call-1-0');
      assert.deepEqual(producerResults[0].output, {
        type: 'json', value: { fixtureOutput: 'producer-result', ok: !failProducer },
      });
      sawProducerResult = true;
    }
    const names = !staged ? ['produce', ...readers] : step === 1 ? ['produce'] : failProducer ? [] : readers;
    return {
      stream: new ReadableStream({
        start(controller) {
          controller.enqueue({ type: 'stream-start', warnings: [] });
          controller.enqueue({ type: 'response-metadata', id: 'step-' + step, modelId: 'local-stub', timestamp: new Date(0) });
          for (const [i, toolName] of names.entries()) {
            controller.enqueue({ type: 'tool-call', toolCallType: 'function', toolCallId: 'call-' + step + '-' + i, toolName, input: '{}' });
          }
          controller.enqueue({ type: 'finish', finishReason: names.length ? 'tool-calls' : 'stop', usage: { inputTokens: 1, outputTokens: 1, totalTokens: 2 } });
          controller.close();
        },
      }),
    };
  },
};
const agent = new Agent({ id: 'staged-reads', name: 'Staged reads fixture', instructions: 'Use only the local fixture tools.', model, tools });
const options = { maxSteps: staged ? 2 : 1, toolCallConcurrency: mode === 'serial' ? 1 : { limit: 5, strategy: 'called' } };
if (staged) {
  options.prepareStep = ({ stepNumber }) => {
    const activeTools = stepNumber === 0 ? ['produce'] : shared.version === expectedVersion ? readers : [];
    activeByStep.push([...activeTools]);
    const toolChoice = stepNumber === 0 ? { type: 'tool', toolName: 'produce' } : activeTools.length ? 'required' : 'none';
    return { activeTools, toolChoice };
  };
}
const run = await agent.stream('Run the synthetic reads.', options);
for await (const event of run.fullStream) assert.notEqual(event.type, 'error');
assert.equal(modelSteps, staged ? 2 : 1);
assert.equal(sawProducerResult, staged);
assert.deepEqual(activeByStep, staged ? [['produce'], failProducer ? [] : readers] : []);
assert.deepEqual(spans.map(span => span.name).sort(), (failProducer ? ['produce'] : ['produce', ...readers]).sort());

const readyReads = observed.filter(version => version === expectedVersion).length;
const readerSpans = spans.filter(span => span.group === 'reads');
const producer = spans.find(span => span.name === 'produce');
const producerFinishedFirst = readerSpans.length > 0 && readerSpans.every(span => producer.end_ns <= span.start_ns);
console.log(JSON.stringify({
  mode, readyReads, producerFinishedFirst, modelSteps, sawProducerResult,
  producerOK: producer.status === 'ok', trace: { version: 1, clock: 'monotonic', spans: readerSpans },
}));
