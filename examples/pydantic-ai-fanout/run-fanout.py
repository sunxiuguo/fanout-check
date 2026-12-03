import asyncio, json, subprocess, sys, time
from pathlib import Path
from tempfile import TemporaryDirectory
from pydantic_ai import Agent, RunContext, models
from pydantic_ai.messages import ModelResponse, ToolCallPart, TextPart
from pydantic_ai.models.function import FunctionModel

models.ALLOW_MODEL_REQUESTS = False
lookups = ['lookup_a', 'lookup_b', 'lookup_c']

async def measure(mode, directory):
    split = mode == "split"
    stages = [['page'], ['page'], *([[a] for a in lookups] if split else [lookups])]
    spans = []
    next_stage = 0
    model_calls = 0
    def response(_messages, _agent_info):
        nonlocal next_stage, model_calls
        model_calls += 1
        if next_stage == len(stages): return ModelResponse([TextPart('done')])
        next_stage += 1
        return ModelResponse([ToolCallPart(name, {}, f'{next_stage}-{name}') for name in stages[next_stage-1]])
    def tool_body(name):
        async def perform(ctx: RunContext[None]) -> str:
            t = time.monotonic_ns()
            assert isinstance(ctx.run_id,str) and ctx.run_id and ctx.run_step >= 1
            assert ctx.tool_call_id
            await asyncio.sleep(0.04)
            spans.append({'id':ctx.tool_call_id,'name':name,'group':f'{ctx.run_id}:{ctx.run_step}',
                'start_ns':t,'end_ns':time.monotonic_ns(),'status':'ok'})
            return 'synthetic'
        return perform
    agent = Agent(FunctionModel(response))
    for name in ['page', *lookups]:
        agent.tool(name=name, sequential=mode == "serial")(tool_body(name))
    got = await agent.run('synthetic pagination and lookup, no external calls')
    assert got.output == 'done' and model_calls == len(stages) + 1
    step = str(got.run_id) + ':3'
    by_step = {}
    for row in spans:
        prefix, n = row['group'].rsplit(':',1)
        assert prefix == got.run_id
        by_step.setdefault(int(n),[]).append(row['name'])
    expected = {1: ['page'], 2: ['page']}
    expected.update({3+i: [name] for i, name in enumerate(lookups)} if split else {3: lookups})
    assert {k: sorted(v) for k, v in by_step.items()} == expected
    which = mode
    trace_path = directory / (which + '.trace.json')
    contract_path = directory / (which + '.contract.json')
    trace_path.write_text(json.dumps({'version':1,'clock':'monotonic','spans':spans}))
    contract_path.write_text(json.dumps({'version':1,'allow_unlisted_groups':True,
        'groups':[{'name':step,'members':lookups,'min_peak':3,'max_peak':3}]}))
    cmd = [sys.executable,'-m','fanout_check',str(trace_path),'--contract',str(contract_path),'--format','json']
    proc = subprocess.run(cmd, capture_output=True,text=True,timeout=15)
    assert proc.returncode == int(mode != 'batch'), (proc.returncode,proc.stdout,proc.stderr)
    report=json.loads(proc.stdout)
    assert report['status']==('pass' if mode == 'batch' else 'fail')
    codes=[x['code'] for x in report['findings']]
    metrics = report['groups'][0]['metrics']
    if split:
        assert metrics is None
        assert by_step[3]==['lookup_a'] and len(by_step)==5
        assert codes.count('MEMBER_COUNT')==2
    else:
        assert sorted(by_step[3])==lookups and len(by_step)==3
        assert codes == ([] if mode == 'batch' else ['LIMIT_VIOLATION'])
        assert metrics['peak'] == (3 if mode == 'batch' else 1)
    print(which, 'steps',dict(sorted(by_step.items())), 'exit',proc.returncode,'peak', None if metrics is None else metrics['peak'], 'findings', codes)

async def main():
    with TemporaryDirectory(prefix='fanout-pydantic-') as temp:
        for mode in ('batch', 'serial', 'split'):
            await measure(mode, Path(temp))

if __name__ == '__main__':
    asyncio.run(main())
