import assert from 'node:assert/strict';
import {setTimeout as delay} from 'node:timers/promises';
import {Agent} from '@mastra/core/agent';
import {createTool} from '@mastra/core/tools';
import {z} from 'zod/v4';

const names = ['catalog', 'summary'];
const mode = process.argv[2];
assert.ok(mode === 'serial' || mode === 'parallel');
const spans = [];
const now = process.hrtime.bigint();
const elapsed = () => Number(process.hrtime.bigint() - now);
const inputSchema = z.object({keyword: z.string()});
const tools = Object.fromEntries(names.map(id => [id, createTool({
  id, description: id, inputSchema,
  execute: async () => {
    const start_ns = elapsed();
    await delay(50);
    spans.push({id, name:id, group:'lookup', start_ns, end_ns:elapsed(), status:'ok'});
    return {ok:true};
  },
})]));
tools.unused_gate = createTool({
  id:'unused_gate', description:'Fixture approval tool that must never run', inputSchema,
  requireApproval:true,
  execute: async () => assert.fail('The mock should never request the gated tool.'),
});
const streamOf = (events) => new ReadableStream({
  start(controller) {
    for (const event of events) controller.enqueue(event);
    controller.close();
  },
});
const model = {
  specificationVersion:'v2',
  provider:'local-fixture',
  modelId:'local-stub',
  supportedUrls:{},
  doGenerate: async () => assert.fail('Only streaming is exercised.'),
  doStream: async () => ({
    stream: streamOf([
      {type:'stream-start', warnings:[]},
      {type:'response-metadata', id:'synthetic', modelId:'local-stub', timestamp:new Date()},
      ...names.map((toolName, i) => ({
        type:'tool-call', toolCallType:'function', toolCallId:`mock-${i}`, toolName,
        input:JSON.stringify({keyword:'synthetic'}),
      })),
      {type:'finish', finishReason:'tool-calls', usage:{inputTokens:1,outputTokens:1,totalTokens:2}},
    ]),
    rawCall:{rawPrompt:null,rawSettings:{}},
    warnings:[],
  }),
};
globalThis.fetch = async () => assert.fail('Network fetch is not part of the synthetic example.');
const agent = new Agent({id:'local-fanout-check',name:'local-fanout-check',instructions:'Run only the two fixture lookups.',model,tools});
const run = await agent.stream('Run the synthetic lookups.', {
  maxSteps:1,
  toolCallConcurrency: mode === 'parallel' ? {limit:2,strategy:'called'} : 2,
});
for await (const event of run.fullStream) assert.notEqual(event.type, 'error');
assert.deepEqual(spans.map(x => x.name).sort(), names);
console.log(JSON.stringify({version:1,clock:'monotonic',spans}));
