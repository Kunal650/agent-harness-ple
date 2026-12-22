"""Mock tests: no API key, no network, no Docker. Run: python3 -m pytest tests/
or python3 tests/test_harness.py"""
import asyncio
import base64
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from harness import (CallBudgetExhausted, Harness, ModelClient,
                     TaskContext, Transport, calc,
                     extract_deliverables, normalize_write_path,
                     package_script)


def test_calc():
    assert abs(calc("2*(3+4)**2")["result"] - 98) < 1e-9
    assert abs(calc("sqrt(2)*1000", "mm", "m")["result"] - 1.41421356) < 1e-6
    assert abs(calc("10", "kip", "kN")["result"] - 44.482216) < 1e-5
    assert calc("1", "m", "kg")["ok"] is False          # incompatible units
    assert calc("__import__('os')")["ok"] is False       # no code execution
    assert calc("open('/etc/passwd')")["ok"] is False
    assert calc("1/0")["ok"] is False


def test_extract_deliverables():
    text = ("Write /app/out/memo.md and results/workbook.xlsx; read spec.pdf. "
            "Again /app/out/memo.md.")
    assert extract_deliverables(text) == ["/app/out/memo.md",
                                          "results/workbook.xlsx", "spec.pdf"]


class FakeEvaluator:
    """In-memory task container speaking the competition protocol."""

    def __init__(self):
        self.files = {}
        self.frames = []
        self.inbox = asyncio.Queue()

    async def send(self, raw):  # harness -> evaluator
        frame = json.loads(raw)
        self.frames.append(frame)
        if frame["type"] in ("exec", "read_file", "write_file", "http"):
            await self.inbox.put(json.dumps(self._result(frame)))

    async def recv(self):  # evaluator -> harness
        return await self.inbox.get()

    def _result(self, f):
        if f["type"] == "exec":
            return {"type": "result", "id": f["id"], "exit_code": 0,
                    "output": "input.txt\n", "truncated": False,
                    "timed_out": False}
        if f["type"] == "read_file":
            data = self.files.get(f["path"], b"load = 10 kip\n")
            return {"type": "result", "id": f["id"], "ok": True,
                    "content_b64": base64.b64encode(data).decode(),
                    "size": len(data), "truncated": False}
        if f["type"] == "write_file":
            self.files[f["path"]] = base64.b64decode(f["content_b64"])
            return {"type": "result", "id": f["id"], "ok": True,
                    "size": len(self.files[f["path"]])}
        return {"type": "result", "id": f["id"], "ok": True, "status": 200,
                "headers": {}, "body_b64": base64.b64encode(
                    json.dumps({"result": {"tools": [
                        {"name": "mail_search", "description": "search mail"}]}}
                    ).encode()).decode(), "truncated": False}


def scripted_model():
    """Planner -> worker (calc+write) -> verifier PASS, by call order."""
    replies = [
        {"role": "assistant", "content": "Plan: write /app/out/memo.md"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c1", "type": "function", "function": {
                "name": "calc",
                "arguments": json.dumps({"expression": "10", "from_unit": "kip",
                                         "to_unit": "kN"})}}]},
        {"role": "assistant", "content": "", "tool_calls": [
            {"id": "c2", "type": "function", "function": {
                "name": "write_file",
                "arguments": json.dumps({"path": "/app/out/memo.md",
                                         "content": "Load = 44.48 kN\n"})}}]},
        {"role": "assistant", "content": "Wrote /app/out/memo.md (44.48 kN)."},
        {"role": "assistant", "content": "PASS"},
    ]
    state = {"i": 0}

    def opener(payload):
        msg = replies[min(state["i"], len(replies) - 1)]
        state["i"] += 1
        return {"choices": [{"message": msg}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 20,
                          "prompt_tokens_details": {"cached_tokens": 80}}}
    return ModelClient(model="mock", opener=opener)


def test_full_solve_protocol():
    async def run():
        ev = FakeEvaluator()
        transport = Transport(ev.send, ev.recv)
        await transport.start()
        harness = Harness(transport, scripted_model())
        harness.min_tool_calls = {k: 0 for k in harness.min_tool_calls}
        ctx = TaskContext(
            instruction="Convert the load and write /app/out/memo.md",
            limits={"agent_timeout_sec": 3600})
        summary = await harness.solve(ctx)
        assert "memo.md" in summary and "PASS" in summary
        assert ev.files["/app/out/memo.md"] == b"Load = 44.48 kN\n"
        types = [f["type"] for f in ev.frames]
        assert "write_file" in types and "usage" in types and "log" in types
        assert harness.model.usage.calls == 5
        assert harness.phase_usage == {"planner": 1, "worker": 3, "verifier": 1}
    asyncio.run(run())


def test_model_retry_strips_params_on_400():
    import urllib.error
    calls = []

    def opener(payload):
        calls.append(dict(payload))
        if len(calls) == 1:
            raise urllib.error.HTTPError("u", 400, "bad", {}, None)
        return {"choices": [{"message": {"role": "assistant", "content": "ok"}}],
                "usage": {}}
    m = ModelClient(model="mock", opener=opener)
    assert m.chat([{"role": "user", "content": "hi"}])["content"] == "ok"
    assert "reasoning_effort" in calls[0] and "reasoning_effort" not in calls[1]


def test_call_budget_and_shrink_and_sse():
    import os
    os.environ["HARNESS_CALL_BUDGET"] = "2"
    try:
        m = ModelClient(model="mock", opener=lambda payload: {
            "choices": [{"message": {"role": "assistant", "content": "ok"}}],
            "usage": {}})
        m.chat([{"role": "user", "content": "x" * 90000}])
        m.chat([{"role": "user", "content": "hi"}])
        try:
            m.chat([{"role": "user", "content": "hi"}])
            raise AssertionError("budget not enforced")
        except CallBudgetExhausted:
            pass
        assert m.attempts == 2
    finally:
        del os.environ["HARNESS_CALL_BUDGET"]
    payload = {"messages": [{"role": "system", "content": "s"},
                            {"role": "user", "content": "y" * 50000}]}
    ModelClient._shrink(payload, 10000)
    assert sum(len(m["content"]) for m in payload["messages"]) <= 11000
    chunks = [
        {"choices": [{"delta": {"content": "Hel"}}]},
        {"choices": [{"delta": {"content": "lo", "tool_calls": [
            {"index": 0, "id": "c1", "function": {
                "name": "bash", "arguments": '{"command": "ls"}'}}]}}],
         "usage": {"prompt_tokens": 5, "completion_tokens": 2}},
    ]
    sse = [("data: " + json.dumps(c)).encode() for c in chunks]
    sse.append(b"data: [DONE]")
    resp = ModelClient._parse_sse(sse)
    msg = resp["choices"][0]["message"]
    assert msg["content"] == "Hello"
    assert msg["tool_calls"][0]["function"]["name"] == "bash"
    assert resp["usage"]["prompt_tokens"] == 5


def test_normalize_and_package_wrong_paths():
    import subprocess
    import tempfile
    import time
    import zipfile
    dels = ["output/submission.zip", "schedule.xlsx", "plan.dxf",
            "basis.md"]
    assert normalize_write_path(
        "/filesystem/task__blind/output/schedule.xlsx", dels) \
        == "output/schedule.xlsx"
    assert normalize_write_path("plan.dxf", dels) == "output/plan.dxf"
    assert normalize_write_path("_notes.md", dels) == "_notes.md"
    with tempfile.TemporaryDirectory() as td:
        # Model wrote deliverables at wrong places: root + nested dir.
        os.makedirs(os.path.join(td, "deep", "nested"))
        os.makedirs(os.path.join(td, "input"))
        with open(os.path.join(td, "schedule.xlsx"), "wb") as f:
            f.write(b"xlsx-bytes")
        with open(os.path.join(td, "deep", "nested", "basis.md"),
                  "w") as f:
            f.write("# basis\n")
        with open(os.path.join(td, "input", "plan.dxf"), "w") as f:
            f.write("INPUT COPY MUST NOT PACKAGE")
        dels = dels + [os.path.join(td, "taskdir", "output",
                                    "submission.zip")]
        script = package_script(dels, time.time() - 60, td)
        r = subprocess.run(["bash", "-c", script], cwd=td,
                           capture_output=True, text=True)
        assert "PACKAGED" in r.stdout, r.stdout + r.stderr
        zpath = os.path.join(td, "output", "submission.zip")
        with zipfile.ZipFile(zpath) as z:
            assert sorted(z.namelist()) == ["basis.md",
                                            "schedule.xlsx"]
            assert z.testzip() is None
        # Also staged into the absolute candidate zip directory.
        zpath2 = os.path.join(td, "taskdir", "output",
                              "submission.zip")
        assert os.path.exists(zpath2)


if __name__ == "__main__":
    test_calc(); test_extract_deliverables(); test_full_solve_protocol()
    test_model_retry_strips_params_on_400()
    test_call_budget_and_shrink_and_sse()
    test_normalize_and_package_wrong_paths()
    print("ALL TESTS PASS")
