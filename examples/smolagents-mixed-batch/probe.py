"""Local offline probe for mixed read/write scheduling. No external model or real write."""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier, Event, Lock
import sys

def offline_guard(event, args):
    if event in {"socket.connect", "socket.bind", "socket.getaddrinfo", "subprocess.Popen"}:
        raise RuntimeError("This probe does not allow network or child processes")

sys.addaudithook(offline_guard)
from smolagents import Model, ToolCallingAgent, tool
from smolagents.models import ChatMessage, ChatMessageToolCall, ChatMessageToolCallFunction, MessageRole
from fanout_check import Recorder, check

CONTRACT = {"version": 1, "groups": [
    {"name": "writer", "members": ["write-1", "write-2"], "max_peak": 1},
    {"name": "lookups", "members": ["read-a", "read-b"], "min_peak": 2},
]}

def require(condition, message):
    if not condition:
        raise RuntimeError(message)

def model_call(ident, name, arguments):
    return ChatMessageToolCall(id=ident, type="function",
        function=ChatMessageToolCallFunction(name=name, arguments=arguments))

def answer(calls):
    return ChatMessage(role=MessageRole.ASSISTANT, content="", tool_calls=calls)

class Scripted(Model):
    def __init__(self):
        super().__init__(model_id="synthetic")
        self.responses = iter([
            answer([model_call("c1", "append_item", {"ordinal": 1}),
                    model_call("c2", "append_item", {"ordinal": 2}),
                    model_call("r1", "read_a", {}), model_call("r2", "read_b", {})]),
            answer([model_call("f1", "final_answer", {"answer": "done"})]),
        ])
        self.generations = 0

    def generate(self, messages, **kwargs):
        self.generations += 1
        return next(self.responses)

def scenario(mode):
    recorder = Recorder()
    ledger = []
    mutex = Lock()
    ready_one, committed_two = Event(), Event()
    parallel = mode != "native-1"
    read_barrier = Barrier(2, timeout=3)

    @tool
    def append_item(ordinal: int) -> str:
        """Append to the synthetic in-memory ledger.

        Args:
            ordinal: The expected position in the scripted batch.
        """
        with recorder.span(f"write-{ordinal}", group="writer"):
            if mode == "native-4" and ordinal == 1:
                ready_one.set()
                require(committed_two.wait(3), "second write did not complete")
            if mode == "native-4" and ordinal == 2:
                require(ready_one.wait(3), "first write did not start")
            with mutex:
                ledger.append(ordinal)
            if ordinal == 2:
                committed_two.set()
        return "ok"

    @tool
    def read_a() -> str:
        """Read synthetic catalog A."""
        with recorder.span("read-a", group="lookups"):
            if parallel:
                read_barrier.wait()
        return "a"

    @tool
    def read_b() -> str:
        """Read synthetic catalog B."""
        with recorder.span("read-b", group="lookups"):
            if parallel:
                read_barrier.wait()
        return "b"

    if mode.startswith("native-"):
        model = Scripted()
        agent = ToolCallingAgent(tools=[append_item, read_a, read_b], model=model,
             max_steps=2, max_tool_threads=int(mode[-1]), verbosity_level=-1)
        result = agent.run("Execute the synthetic mixed batch and return done.")
        require(str(result) == "done" and model.generations == 2, "SDK flow did not finish as scripted")
    else:
        # Application-side comparison only. This is not a smolagents dispatch option.
        order = [1, 2] if mode == "grouped-control" else [2, 1]
        with ThreadPoolExecutor(max_workers=2) as pool:
            reads = [pool.submit(read_a), pool.submit(read_b)]
            for ordinal in order:
                append_item(ordinal=ordinal)
            for f in reads:
                f.result(timeout=3)

    report = check(recorder.trace(), CONTRACT)
    peaks = {g["name"]: g["metrics"]["peak"] for g in report["groups"]}
    result = (report["status"], ledger == [1, 2], peaks["writer"], peaks["lookups"], ledger)
    require(all(f["code"] == "LIMIT_VIOLATION" for f in report["findings"]), "unexpected audit failure")
    return result

expected = {
    "native-4": ("fail", False, 2, 2, [2, 1]),
    "native-1": ("fail", True, 1, 1, [1, 2]),
    "grouped-control": ("pass", True, 1, 2, [1, 2]),
    "reversed-control": ("pass", False, 1, 2, [2, 1]),
}
for mode, want in expected.items():
    result = scenario(mode)
    require(result == want, f"{mode}: {result} != {want}")
    print(json.dumps({"scenario": mode, "timing":result[0],"order_ok": result[1],
                      "writer_peak":result[2],"read_peak":result[3],"committed":result[4]}))
