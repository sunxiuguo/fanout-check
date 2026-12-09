"""Run native SDK retry and fan-out controls against a scripted local transport."""

import asyncio, json, sys

def offline_guard(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "subprocess.Popen"}:
        raise RuntimeError("External network/process use is disabled")

if not __debug__:
    raise RuntimeError("Run this example without -O so its regression checks are active.")

sys.addaudithook(offline_guard)
import httpx2
from openai import AsyncOpenAI
from fanout_check import Recorder, check
from pydantic_ai import Agent,ModelRetry,RunContext
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.openai import OpenAIProvider
from pydantic_ai.retries import AsyncHTTPX2TenacityTransport
from tenacity import retry_if_exception,stop_after_attempt,wait_none

def choice(*pairs,text=None):
    return {"id":"local-synthetic","object":"chat.completion","created":1,
        "model":"gpt-4o-mini","choices":[{"index":0,"finish_reason":"tool_calls" if pairs else "stop",
        "message":{"role":"assistant","content":text,**({"tool_calls":[
          {"id":f"call_{label}","type":"function","function":{"name":name,"arguments":json.dumps({"label":label})}}
          for name,label in pairs]} if pairs else {})}}]}

async def main(serial):
    recorder=Recorder()
    attempts=[]; batches=[]; steps={}; in_flight=set(); peak=0
    rendezvous=asyncio.Event()
    replies=[None,choice(("page","page-1")),choice(("page","page-2")),choice(("page","rejected")),
             choice(("read","a"),("read","b"),("read","c")),choice(text="done")]
    async def mock(req):
        assert req.url.host=="local-preview.invalid"
        raw=await req.aread()
        attempts.append((req,raw))
        i=len(attempts)-1
        return httpx2.Response(503 if i==0 else 200,json={"error":{"message":"synthetic retry"}} if i==0 else replies[i])
    class Tracked(AsyncHTTPX2TenacityTransport):
        async def handle_async_request(self,req):
            batches.append(req)
            return await super().handle_async_request(req)
    retry=Tracked({"retry":retry_if_exception(lambda e:isinstance(e,httpx2.HTTPStatusError) and e.response.status_code==503),
       "stop":stop_after_attempt(2),"wait":wait_none(),"reraise":True},
       wrapped=httpx2.MockTransport(mock),validate_response=lambda r:r.raise_for_status())
    async with httpx2.AsyncClient(transport=retry,trust_env=False) as client:
        sdk=AsyncOpenAI(api_key="synthetic-placeholder",base_url="https://local-preview.invalid/v1",http_client=client,max_retries=0)
        agent=Agent(OpenAIChatModel("gpt-4o-mini",provider=OpenAIProvider(openai_client=sdk)))
        @agent.tool
        async def page(ctx: RunContext[None],label:str)->str:
            """Read one synthetic pagination response."""
            steps[label]=(str(ctx.run_id),ctx.run_step)
            if label=="rejected": raise ModelRetry("Use read after pagination.")
            return label
        @agent.tool
        async def read(ctx: RunContext[None],label:str)->str:
            """Read an independent synthetic item."""
            nonlocal peak
            steps[label]=(str(ctx.run_id),ctx.run_step)
            with recorder.span(label, group=f"step-{ctx.run_step}"):
                in_flight.add(label)
                peak=max(peak,len(in_flight))
                if not serial:
                    if len(in_flight)==3:
                        rendezvous.set()
                    await asyncio.wait_for(rendezvous.wait(),timeout=2)
                in_flight.remove(label)
            return label
        result=await agent.run("Synthetic pagination, correction and fan-out.")
    assert result.output=="done"
    assert len(batches)==5 and len(attempts)==6
    assert attempts[0][0] is attempts[1][0] is batches[0] and attempts[0][1]==attempts[1][1]
    sent_before=json.loads(attempts[3][1])["messages"]
    sent_after=json.loads(attempts[4][1])["messages"]
    def correction_sent(messages):
        return any(msg.get("role")=="tool" and msg.get("tool_call_id")=="call_rejected"
                   and "Use read after pagination." in msg.get("content","") for msg in messages)
    assert not correction_sent(sent_before) and correction_sent(sent_after)
    assert len({run for run,_ in steps.values()})==1
    s={label:i for label,(_,i) in steps.items()}
    assert s["page-1"]<s["page-2"]<s["rejected"]<s["a"]==s["b"]==s["c"]
    assert peak==(1 if serial else 3)
    group=f"step-{s['a']}"
    contract={"version":1,"groups":[{"name":group,"members":["a","b","c"],"min_peak":3}]}
    trace=recorder.trace()
    result_report=check(trace,contract)
    bad_trace={**trace,"spans":[{**span,"group":"wrong-step"} if span["name"]=="b" else span for span in trace["spans"]]}
    wrong_step=check(bad_trace,contract)
    assert result_report["status"]==("fail" if serial else "pass"),result_report
    assert wrong_step["status"]=="fail",wrong_step
    assert any(f["code"]=="MEMBER_COUNT" and f.get("member")=="b" for f in wrong_step["findings"]),wrong_step
    print(json.dumps(dict(mode="serial" if serial else "parallel",outer_requests=len(batches),inner_attempts=len(attempts),http_retry_same_request=True,correction_sent=True,steps=s,peak=peak,timing=result_report["status"],split_step=wrong_step["status"]),sort_keys=True))

async def controls():
    for mode in (False, True):
        await asyncio.wait_for(main(mode),timeout=15)

asyncio.run(controls())
