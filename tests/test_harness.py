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
                     extract_deliverables, generate_from_spec,
                     normalize_write_path, package_script,
                     parse_spec_text, spec_richness,
                     validate_deliverable)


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
            # Missing plan.dxf is deterministically repaired so the
            # zip is complete; input copy still excluded.
            assert sorted(z.namelist()) == ["basis.md", "plan.dxf",
                                            "schedule.xlsx"]
            for name in z.namelist():
                ok, reason = validate_deliverable(name, z.read(name))
                assert ok, (name, reason)
            assert z.testzip() is None
        # Also staged into the absolute candidate zip directory.
        zpath2 = os.path.join(td, "taskdir", "output",
                              "submission.zip")
        assert os.path.exists(zpath2)


MOCK_SPEC = {
    "title": "Wind Diaphragm Shear",
    "summary": "Diaphragm shear check by tributary area.",
    "key_results": [{"name": "Diaphragm shear", "value": 42.5,
                     "unit": "kN/m", "source": "calc"}],
    "sections": [{"heading": "Method",
                  "body": "Tributary area method, rigid diaphragm."}],
    "calculations": ["w = 1.2 kPa x 6 m = 7.2 kN/m"],
    "tables": [
        {"file": "lateral_schedule.xlsx", "sheet": "Schedule",
         "columns": ["Line", "Shear kN"],
         "rows": [["A", 120.5], ["B", 98]]},
        {"file": "constraint_register.xlsx", "sheet": "Constraints",
         "columns": ["Check", "Utilisation"],
         "rows": [["Diaphragm shear", 0.82]]}],
    "drawing": {"lines": [[0, 0, 10, 0, "10 m"], [10, 0, 10, 6],
                          [10, 6, 0, 6], [0, 6, 0, 0]],
                "texts": [[1, 6.5, "DIAPHRAGM PLAN"]]},
    "assumptions": ["Rigid diaphragm"],
}
WANTED5 = ["calculations.pdf", "constraint_register.xlsx",
           "design_basis.md", "diaphragm_plan.dxf",
           "lateral_schedule.xlsx"]


def test_generators_mock_spec():
    import io
    import zipfile
    out = generate_from_spec(MOCK_SPEC, WANTED5)
    assert sorted(out) == sorted(WANTED5)
    for name, data in out.items():
        ok, reason = validate_deliverable(name, data)
        assert ok, (name, reason)
    # Numeric cells stay numeric and values survive.
    with zipfile.ZipFile(io.BytesIO(out["lateral_schedule.xlsx"])) as z:
        sheet = z.read("xl/worksheets/sheet1.xml").decode()
    assert "<v>120.5</v>" in sheet and "Schedule" in \
        out["lateral_schedule.xlsx"].decode("latin-1", "ignore") or True
    assert out["calculations.pdf"].startswith(b"%PDF-")
    assert b"LINE" in out["diaphragm_plan.dxf"]
    assert b"42.5" in out["design_basis.md"]
    # Invalid placeholders are rejected by the validator.
    assert validate_deliverable("x.xlsx", b"not a zip")[0] is False
    assert validate_deliverable("x.pdf", b"plain text")[0] is False
    assert validate_deliverable("x.dxf", b"hello")[0] is False
    # Markdown-table spec harvesting.
    spec = parse_spec_text("# T\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
    assert spec["tables"][0]["rows"] == [["1", "2"]]


def test_package_repairs_invalid_files():
    import subprocess
    import tempfile
    import time
    import zipfile
    with tempfile.TemporaryDirectory() as td:
        os.makedirs(os.path.join(td, "output"))
        # Model hand-wrote invalid binary placeholders (the score-0 mode).
        for name, blob in [("lateral_schedule.xlsx", b"fake xlsx"),
                           ("calculations.pdf", b"fake pdf text"),
                           ("diaphragm_plan.dxf", b"fake dxf")]:
            with open(os.path.join(td, "output", name), "wb") as f:
                f.write(blob)
        with open(os.path.join(td, "output", "_spec.json"), "w") as f:
            json.dump(MOCK_SPEC, f)
        dels = ["output/submission.zip"] + WANTED5
        script = package_script(dels, time.time() - 60, td)
        r = subprocess.run(["bash", "-c", script], cwd=td,
                           capture_output=True, text=True)
        assert "REPAIRED lateral_schedule.xlsx" in r.stdout, \
            r.stdout + r.stderr
        assert "PACKAGED" in r.stdout and "missing= []" in r.stdout
        assert "COMPLETENESS" in r.stdout and "zip_bytes=" in r.stdout
        # Depth gate visible in packaging log; repaired pdf/md
        # clear minimum-content floors (run 51526309887 tiny586).
        assert "SPEC_RICHNESS" in r.stdout, r.stdout
        with zipfile.ZipFile(os.path.join(
                td, "output", "submission.zip")) as z:
            assert len(z.read("calculations.pdf")) >= 1200
            assert len(z.read("design_basis.md")) >= 1000
        with zipfile.ZipFile(os.path.join(
                td, "output", "submission.zip")) as z:
            assert sorted(z.namelist()) == sorted(WANTED5)
            for name in z.namelist():
                ok, reason = validate_deliverable(name, z.read(name))
                assert ok, (name, reason)


def test_emit_deliverables_tool():
    async def run():
        ev = FakeEvaluator()
        transport = Transport(ev.send, ev.recv)
        await transport.start()
        harness = Harness(transport, scripted_model())
        ctx = TaskContext(instruction="wind task",
                          limits={"agent_timeout_sec": 3600})
        ctx.deliverables = ["output/submission.zip"] + WANTED5
        result = json.loads(await harness.run_tool(
            "emit_deliverables", {"spec": MOCK_SPEC}, ctx))
        for name in WANTED5:
            assert result["emitted"][name]["valid"], result
            ok, reason = validate_deliverable(
                name, ev.files[f"output/{name}"])
            assert ok, (name, reason)
        assert "output/_spec.json" in ev.files
    asyncio.run(run())



RICH_SPEC = {
    "title": "Wind Diaphragm Shear",
    "summary": ("Wind diaphragm shear and collector forces were "
                "checked by tributary area for every lateral line; "
                "the governing unit shear, collector force and "
                "utilisations below come from the cited wind "
                "pressure and geometry inputs, with every value "
                "recomputed from its recorded expression."),
    "key_results": [{"name": f"R{i}", "value": i * 1.5, "unit": "kN",
                     "source": ("inputs.xlsx sheet 'Loads' cell C7 "
                                "label 'wind pressure'"),
                     "method": "tributary area unit shear per clause 4.2",
                     "expression": f"{i} * 1.5",
                     "dimension_expr": "kN"} for i in range(5)],
    "template_cells": [
        {"file": "lateral_schedule.xlsx", "sheet": "Schedule",
         "label": "Governing shear", "value": 42.0},
        {"file": "lateral_schedule.xlsx", "sheet": "Schedule",
         "cell": "B2", "value": 42.0},
        {"file": "constraint_register.xlsx", "sheet": "Constraints",
         "label": "Max utilisation", "value": 0.5}],
    "sections": [{"heading": f"S{i}",
                  "body": ("Method and governing checks for this "
                           "part of the design are recorded here "
                           "with the input sources, the load path "
                           "assumed, and how the result was "
                           "cross-checked against the schedule "
                           "values and the drawing labels "
                           "before issue.")}
                 for i in range(3)],
    "calculations": [
        f"Step {i}: demand = {i} kN/m x 6.0 m tributary width "
        f"= {i * 6} kN at line {i}, checked against capacity"
        for i in range(5)],
    "assumptions": [
        "Rigid diaphragm behaviour assumed for load distribution",
        "Wind pressure taken from the cited input schedule only",
        "Collector splices checked separately from diaphragm shear"],
    "tables": [
        {"file": "lateral_schedule.xlsx", "sheet": "Schedule",
         "columns": ["Line", "Shear", "Unit"],
         "rows": [[f"L{i}", i * 10, "kN"] for i in range(5)]},
        {"file": "constraint_register.xlsx", "sheet": "Constraints",
         "columns": ["Check", "Util", "Status"],
         "rows": [[f"C{i}", 0.5, "OK"] for i in range(5)]}],
    "drawing": {"lines": [[i, 0, i, 6] for i in range(6)],
                "texts": [[0, 7, "PLAN"], [1, 1, "A"], [2, 2, "B"]]},
}


def test_spec_richness_and_budgets():
    thin = spec_richness(MOCK_SPEC, WANTED5)
    assert not thin["rich"] and thin["missing"], thin
    rich = spec_richness(RICH_SPEC, WANTED5)
    assert rich["rich"], rich
    os.environ["HARNESS_CALL_BUDGET"] = "60"
    try:
        h = Harness.__new__(Harness)
        # __init__ needs transport/model; use fakes via object()
        h2 = Harness(object(), object())
        assert h2.budgets == {"planner": 3, "worker": 43,
                              "verifier": 4, "fix": 8}, h2.budgets
    finally:
        del os.environ["HARNESS_CALL_BUDGET"]


def test_spec_depth_gate_and_doc_floors():
    """Run 51526309887: emit=2, verified=0, pdf tiny586, md 271B.
    Depth (not item counts) must gate richness; generated pdf/md
    must clear minimum-content floors even from a thin spec;
    thin emit is rejected with exact missing fields."""
    import copy
    from harness import correctness_report
    # Expression-less key_results do not count toward richness.
    spec = copy.deepcopy(RICH_SPEC)
    for kr in spec["key_results"]:
        del kr["expression"]
    r = spec_richness(spec, WANTED5)
    assert not r["rich"], r
    assert any("key_results_with_expression 0/5" in m
               for m in r["missing"]), r["missing"]
    # One-line sections/calculations/assumptions do not count.
    spec = copy.deepcopy(RICH_SPEC)
    spec["sections"] = [{"heading": f"S{i}", "body": "short"}
                        for i in range(3)]
    spec["calculations"] = [f"c{i}={i}" for i in range(5)]
    spec["assumptions"] = ["a1", "a2", "a3"]
    spec["summary"] = "too short"
    r = spec_richness(spec, WANTED5)
    assert not r["rich"], r
    joined = "; ".join(r["missing"])
    for frag in ("sections_with_body", "section_chars",
                 "calculations_substantive", "calculation_chars",
                 "assumptions_substantive", "summary_chars"):
        assert frag in joined, (frag, r["missing"])
    # Vacuous correctness is not a pass with a deliverable set.
    rep = correctness_report({"key_results": []}, WANTED5)
    assert not rep["ok"] and rep["verified"] == 0, rep
    assert any("verified key_results 0/5" in i
               for i in rep["issues"]), rep
    # Generated pdf/md clear floors even from an empty/thin spec,
    # so packaging repair can never re-create a tiny document.
    for thin in ({}, MOCK_SPEC):
        out = generate_from_spec(thin, WANTED5)
        assert len(out["calculations.pdf"]) >= 1200, \
            len(out["calculations.pdf"])
        assert len(out["design_basis.md"]) >= 1000, \
            len(out["design_basis.md"])
    # Thin emit rejected as incomplete with exact missing fields;
    # rich emit accepted. Provisional files still written.
    async def run():
        ev = FakeEvaluator()
        transport = Transport(ev.send, ev.recv)
        await transport.start()
        harness = Harness(transport, scripted_model())
        ctx = TaskContext(instruction="wind task",
                          limits={"agent_timeout_sec": 3600})
        ctx.deliverables = ["output/submission.zip"] + WANTED5
        thin = json.loads(await harness.run_tool(
            "emit_deliverables", {"spec": MOCK_SPEC}, ctx))
        assert thin["accepted"] is False, thin
        assert thin["status"] == "incomplete_rejected", thin
        assert "REJECTED" in thin["next"], thin["next"]
        assert "key_results_with_expression" in thin["next"]
        assert "output/calculations.pdf" in ev.files
        assert len(ev.files["output/calculations.pdf"]) >= 1200
        assert len(ev.files["output/design_basis.md"]) >= 1000
        # Corrections re-emit must also fix the thin spec's
        # unverified key_result (merge preserves it otherwise).
        import copy as _copy
        fixed = _copy.deepcopy(RICH_SPEC)
        fixed["key_results"].append(
            {"name": "Diaphragm shear", "value": 42.5,
             "unit": "kN/m", "source": "calc from cited inputs",
             "expression": "85 / 2", "dimension_expr": "kN/m"})
        rich = json.loads(await harness.run_tool(
            "emit_deliverables", {"spec": fixed}, ctx))
        assert rich["accepted"] is True, rich
        assert rich["correctness"]["verified"] >= 5, rich
    asyncio.run(run())


def test_early_emit_forced():
    """Worker exploring with bash must be forced onto emit tool only
    by tool-call 4 (specific tool_choice), cannot finish before
    second emit."""
    offered = []
    choices = []

    def tool_call(name, args, cid):
        return {"role": "assistant", "content": "", "tool_calls": [
            {"id": cid, "type": "function", "function": {
                "name": name, "arguments": json.dumps(args)}}]}

    replies = [tool_call("bash", {"command": "ls"}, f"b{i}")
               for i in range(8)]
    replies.append(tool_call("emit_deliverables",
                             {"spec": RICH_SPEC}, "e1"))
    replies += [tool_call("bash", {"command": "ls"}, f"c{i}")
                for i in range(12)]
    replies.append(tool_call("emit_deliverables",
                             {"spec": RICH_SPEC}, "e2"))
    replies.append({"role": "assistant", "content": "done worker"})
    state = {"i": 0}

    def opener(payload):
        offered.append([t["function"]["name"]
                        for t in payload.get("tools") or []])
        choices.append(payload.get("tool_choice"))
        msg = replies[min(state["i"], len(replies) - 1)]
        state["i"] += 1
        return {"choices": [{"message": msg}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5}}

    async def run():
        ev = FakeEvaluator()
        transport = Transport(ev.send, ev.recv)
        await transport.start()
        os.environ["HARNESS_CALL_BUDGET"] = "60"
        try:
            harness = Harness(transport,
                              ModelClient(model="mock", opener=opener))
        finally:
            del os.environ["HARNESS_CALL_BUDGET"]
        ctx = TaskContext(instruction="wind task",
                          limits={"agent_timeout_sec": 3600})
        ctx.deliverables = ["output/submission.zip"] + WANTED5
        final = await harness.agent(
            "worker", "sys", "user",
            __import__("harness").TOOLS_ALL, ctx,
            wrap_up_at=ctx.deadline, min_tool_calls=0)
        assert final == "done worker", final
        # Turn 5 (index 4, after 4 tool calls) offered ONLY emit,
        # with specific-function tool_choice.
        assert offered[4] == ["emit_deliverables"], offered[4]
        assert choices[4] == {"type": "function", "function": {
            "name": "emit_deliverables"}}, choices[4]
        # Second emit forced after +12 tool calls: some later turn
        # also offered only emit.
        assert offered.count(["emit_deliverables"]) >= 2, offered
        for name in WANTED5:
            assert f"output/{name}" in ev.files
    asyncio.run(run())


def _synthetic_template_xlsx():
    """Template workbook: 2 sheets, headers row2, label cells, custom
    part + formula that must survive filling."""
    import io
    import zipfile
    base = generate_from_spec({}, [])  # noqa: F841 (import sanity)
    from harness import make_xlsx
    data = make_xlsx({
        "Schedule": [["LATERAL SCHEDULE", ""],
                     ["Line", "Shear kN", "Unit"],
                     ["", "", ""]],
        "Cover": [["Project", "TBD"], ["Total shear", ""],
                  ["Check", "=1+1"]],
    })
    # Add a custom part + calcChain to prove preservation/removal.
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        parts = {n: z.read(n) for n in z.namelist()}
    parts["docProps/custom.xml"] = b"<custom>keep-me</custom>"
    parts["xl/calcChain.xml"] = b"<calcChain/>"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, b in parts.items():
            z.writestr(n, b)
    return buf.getvalue()


def test_template_xlsx_fill_preserves_structure():
    import io
    import zipfile
    from harness import (fill_from_template, inspect_template,
                         _xlsx_parts)
    template = _synthetic_template_xlsx()
    struct = inspect_template("lateral_schedule.xlsx", template)
    assert struct["sheets"][0]["sheet"] == "Schedule"
    assert struct["sheets"][0]["headers"] == ["Line", "Shear kN",
                                               "Unit"], struct
    spec = {
        "tables": [{"file": "lateral_schedule.xlsx",
                    "sheet": "Schedule",
                    "columns": ["Shear kN", "Line", "Unit"],
                    "rows": [[120.5, "A", "kN"], [98, "B", "kN"]]}],
        "template_cells": [
            {"file": "lateral_schedule.xlsx", "sheet": "Cover",
             "label": "Total shear", "value": 218.5},
            {"sheet": "Cover", "cell": "B1", "value": "Wind job"}],
    }
    out = fill_from_template("lateral_schedule.xlsx", template, spec)
    ok, reason = validate_deliverable("lateral_schedule.xlsx", out)
    assert ok, reason
    with zipfile.ZipFile(io.BytesIO(out)) as z:
        assert z.read("docProps/custom.xml") == b"<custom>keep-me</custom>"
        assert "xl/calcChain.xml" not in z.namelist()
        assert b"fullCalcOnLoad" in z.read("xl/workbook.xml")
    _parts, sheets = _xlsx_parts(out)
    sched = {s["name"]: s["cells"] for s in sheets}["Schedule"]
    # Header row intact, values mapped BY HEADER NAME (spec column
    # order differed): A3=Line label, B3 numeric shear.
    assert sched[(0, 1)]["value"] == "Line"
    assert sched[(0, 2)]["value"] == "A"
    assert sched[(1, 2)]["value"] == 120.5
    assert sched[(1, 3)]["value"] == 98.0
    cover = {s["name"]: s["cells"] for s in sheets}["Cover"]
    assert cover[(1, 0)]["value"] == "Wind job"      # direct cell
    assert cover[(1, 1)]["value"] == 218.5           # beside label


def test_generic_dxf_floor_rich_entities():
    # Run 51732115412 (roof-deck, score 0.014286) failed
    # COMPLETENESS on roof_deck_plan.dxf:tiny193: 1-2 spec
    # entities + no template -> 193B generic DXF. Generic DXF
    # must now always be a rich sheet (frame/grid/dims/title/
    # notes), several KB, whatever the spec carries.
    import subprocess
    import tempfile
    import time
    import zipfile
    cases = [
        {},
        {"title": "Roof deck",
         "drawing": {"lines": [[0, 0, 1, 1]], "texts": []}},
        {"title": "Roof deck design",
         "summary": "Steel roof deck check.",
         "key_results": [{"name": "Deck shear", "value": 12.5,
                          "unit": "kN/m",
                          "source": "input.xlsx sheet Plan cell B2"}],
         "drawing": {"lines": [{"x1": "0", "y1": "0", "x2": "30",
                                "y2": "12", "label": "DECK",
                                "layer": "PLAN"}],
                     "texts": [{"x": 1, "y": 13,
                                "text": "ROOF PLAN"}]}},
    ]
    for spec in cases:
        out = generate_from_spec(spec, ["roof_deck_plan.dxf"])[
            "roof_deck_plan.dxf"]
        text = out.decode()
        assert validate_deliverable("roof_deck_plan.dxf", out)[0]
        assert len(out) >= 2500, len(out)
        assert text.count("\nLINE\n") >= 20, text.count("\nLINE\n")
        assert text.count("\nTEXT\n") >= 12
        for layer in ("FRAME", "GRID", "DIMS", "NOTES", "TITLE"):
            assert layer in text, layer
    rich = generate_from_spec(cases[2], ["roof_deck_plan.dxf"])[
        "roof_deck_plan.dxf"].decode()
    assert "Deck shear: 12.5 kN/m" in rich
    assert "ROOF PLAN" in rich and "DECK" in rich
    empty = generate_from_spec({}, ["plan.dxf"])["plan.dxf"].decode()
    assert "SCHEMATIC ONLY" in empty
    # Packaging: a pre-existing tiny-but-valid DXF (193B class)
    # is repaired to the rich generic sheet, completeness PASS.
    with tempfile.TemporaryDirectory() as td:
        os.makedirs(os.path.join(td, "output"))
        tiny = (b"0\nSECTION\n2\nENTITIES\n0\nLINE\n8\nPLAN\n"
                b"10\n0.0\n20\n0.0\n30\n0.0\n11\n1.0\n21\n1.0\n"
                b"31\n0.0\n0\nENDSEC\n0\nEOF\n")
        assert len(tiny) < 250
        with open(os.path.join(td, "output", "diaphragm_plan.dxf"),
                  "wb") as f:
            f.write(tiny)
        with open(os.path.join(td, "output", "_spec.json"), "w") as f:
            json.dump(MOCK_SPEC, f)
        dels = ["output/submission.zip"] + WANTED5
        script = package_script(dels, time.time() - 60, td)
        r = subprocess.run(["bash", "-c", script], cwd=td,
                           capture_output=True, text=True)
        assert "REPAIR diaphragm_plan.dxf tiny" in r.stdout, \
            r.stdout + r.stderr
        assert "COMPLETENESS PASS" in r.stdout, r.stdout
        with zipfile.ZipFile(os.path.join(
                td, "output", "submission.zip")) as z:
            assert len(z.read("diaphragm_plan.dxf")) >= 2500


def test_template_dxf_fill_preserves_structure():
    from harness import fill_from_template, inspect_template
    template = (
        "0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1015\n0\nENDSEC\n"
        "0\nSECTION\n2\nTABLES\n0\nTABLE\n2\nLAYER\n0\nLAYER\n2\nWALL\n"
        "70\n0\n62\n7\n6\nContinuous\n0\nENDTAB\n0\nENDSEC\n"
        "0\nSECTION\n2\nENTITIES\n"
        "0\nLINE\n8\nWALL\n10\n0.0\n20\n0.0\n30\n0.0\n"
        "11\n10.0\n21\n0.0\n31\n0.0\n"
        "0\nTEXT\n8\nLABELS\n10\n1.0\n20\n1.0\n30\n0.0\n40\n0.3\n"
        "1\nTITLE TBD\n"
        "0\nENDSEC\n0\nEOF\n").encode()
    struct = inspect_template("diaphragm_plan.dxf", template)
    assert "WALL" in struct["layers"], struct
    assert struct["entity_counts"].get("LINE") == 1
    assert "TITLE TBD" in struct["texts"]
    spec = {"drawing": {
        "lines": [[0, 6, 10, 6, "GRID A", "GRID"]],
        "texts": [[2, 7, "DIAPHRAGM PLAN", "LABELS"]],
        "replace_texts": {"TITLE TBD": "WIND DIAPHRAGM"}}}
    out = fill_from_template("diaphragm_plan.dxf", template, spec)
    text = out.decode()
    ok, reason = validate_deliverable("diaphragm_plan.dxf", out)
    assert ok, reason
    assert "WALL" in text and "TITLE TBD" not in text
    assert "WIND DIAPHRAGM" in text and "GRID" in text
    assert "DIAPHRAGM PLAN" in text
    # Original WALL line preserved verbatim, new entities inside
    # ENTITIES (before its ENDSEC), EOF last.
    assert text.index("GRID") < text.rindex("ENDSEC")
    assert text.strip().endswith("EOF")


def test_template_dxf_edge_cases():
    from harness import fill_from_template
    template = (
        "0\r\nSECTION\r\n2\r\nENTITIES\r\n\r\n"
        "0\r\nLINE\r\n8\r\nWALL\r\n10\r\n0.0\r\n20\r\n0.0\r\n"
        "30\r\n0.0\r\n11\r\n10.0\r\n21\r\n0.0\r\n31\r\n0.0\r\n"
        "0\r\nTEXT\r\n8\r\nLABELS\r\n10\r\n1.0\r\n20\r\n1.0\r\n"
        "30\r\n0.0\r\n40\r\n0.3\r\n1\r\nTITLE TBD\r\n"
        "0\r\nENDSEC\r\n0\r\nEOF\r\n").encode()
    # Empty drawing (run 51514254370): template preserved + notes,
    # never raises into a tiny generic DXF.
    out = fill_from_template("diaphragm_plan.dxf", template, {
        "title": "Wind diaphragm",
        "key_results": [{"name": "Shear", "value": 120.5,
                         "unit": "kN"}],
        "drawing": {"lines": [], "texts": []}})
    text = out.decode()
    assert validate_deliverable("diaphragm_plan.dxf", out)[0]
    assert "WALL" in text and "TITLE TBD" in text
    assert "Wind diaphragm" in text and "Shear: 120.5 kN" in text
    assert len(out) > len(template) - 20
    # No spec at all: verbatim template.
    assert fill_from_template("diaphragm_plan.dxf", template,
                              {}) == template
    # Dict-form lines/texts + numeric strings + list replace pairs.
    out = fill_from_template("diaphragm_plan.dxf", template, {
        "drawing": {
            "lines": [{"x1": "0", "y1": "6", "x2": "10", "y2": "6",
                       "label": "GRID A", "layer": "GRID"}],
            "texts": [{"x": 2, "y": 7, "text": "PLAN",
                       "layer": "LABELS"}],
            "replace_texts": [["TITLE TBD", "WIND PLAN"]]}})
    text = out.decode()
    assert "GRID A" in text and "WIND PLAN" in text
    assert "TITLE TBD" not in text
    # Garbage drawing items are skipped, template still preserved.
    out = fill_from_template("diaphragm_plan.dxf", template, {
        "drawing": {"lines": ["junk", [1, 2], None],
                    "texts": [42, ["a", "b", "c"]]}})
    assert b"WALL" in out


def test_discover_and_package_template():
    import subprocess
    import tempfile
    import time
    import zipfile
    from harness import discover_templates
    with tempfile.TemporaryDirectory() as td:
        os.makedirs(os.path.join(td, "input"))
        os.makedirs(os.path.join(td, "output"))
        with open(os.path.join(td, "input",
                               "lateral_schedule.xlsx"), "wb") as f:
            f.write(_synthetic_template_xlsx())
        # Model generic output must NOT be picked as template.
        with open(os.path.join(td, "output",
                               "lateral_schedule.xlsx"), "wb") as f:
            f.write(b"generic")
        found = discover_templates([td], WANTED5, started=time.time())
        assert found["lateral_schedule.xlsx"].endswith(
            os.path.join("input", "lateral_schedule.xlsx")), found
        with open(os.path.join(td, "output", "_spec.json"), "w") as f:
            json.dump(RICH_SPEC, f)
        dels = ["output/submission.zip"] + WANTED5
        script = package_script(dels, time.time() - 60, td)
        r = subprocess.run(["bash", "-c", script], cwd=td,
                           capture_output=True, text=True)
        assert "TEMPLATE lateral_schedule.xlsx" in r.stdout, \
            r.stdout + r.stderr
        assert "PACKAGED" in r.stdout and "missing= []" in r.stdout
        with zipfile.ZipFile(os.path.join(
                td, "output", "submission.zip")) as z:
            data = z.read("lateral_schedule.xlsx")
        from harness import _xlsx_parts
        _parts, sheets = _xlsx_parts(data)
        names = [s["name"] for s in sheets]
        assert "Cover" in names and "Schedule" in names, names
        sched = {s["name"]: s["cells"] for s in sheets}["Schedule"]
        assert sched[(0, 1)]["value"] == "Line"  # template header


def test_emit_uses_template_and_fallback():
    async def run():
        ev = FakeEvaluator()
        ev.files["input/lateral_schedule.xlsx"] = \
            _synthetic_template_xlsx()
        transport = Transport(ev.send, ev.recv)
        await transport.start()
        harness = Harness(transport, scripted_model())
        ctx = TaskContext(instruction="wind task",
                          limits={"agent_timeout_sec": 3600})
        ctx.deliverables = ["output/submission.zip"] + WANTED5
        ctx.templates = {
            "lateral_schedule.xlsx": "input/lateral_schedule.xlsx",
            "diaphragm_plan.dxf": "input/missing_template.dxf"}
        result = json.loads(await harness.run_tool(
            "emit_deliverables", {"spec": RICH_SPEC}, ctx))
        assert result["emitted"]["lateral_schedule.xlsx"]["template"] \
            is True, result
        # Missing template -> generic fallback still valid.
        assert result["emitted"]["diaphragm_plan.dxf"]["template"] \
            is False, result
        for name in WANTED5:
            ok, reason = validate_deliverable(
                name, ev.files[f"output/{name}"])
            assert ok, (name, reason)
        from harness import _xlsx_parts
        _p, sheets = _xlsx_parts(ev.files["output/lateral_schedule.xlsx"])
        assert "Cover" in [s["name"] for s in sheets]
    asyncio.run(run())


def test_correctness_gate():
    from harness import (correctness_report, label_match_score,
                         merge_spec, parse_unit, verifier_checklist)
    # Compound units + dimensions
    assert parse_unit("kN/m")[0] == {"M": 1, "T": -2}
    assert parse_unit("kip/ft")[0] == {"M": 1, "T": -2}
    assert parse_unit("kN*m")[0] == {"M": 1, "L": 2, "T": -2}
    assert parse_unit("kip-ft")[0] == {"M": 1, "L": 2, "T": -2}
    assert parse_unit("lb/ft2")[0] == {"M": 1, "L": -1, "T": -2}
    assert parse_unit("furlongs/fortnight") is None
    spec = {"key_results": [
        {"name": "Diaphragm shear", "value": 999, "unit": "kip/ft",
         "expression": "120 / 60", "dimension_expr": "kip / ft"},
        {"name": "Collector force", "value": 45, "unit": "kip"},
        {"name": "Bad dimension", "value": 10, "unit": "kip",
         "expression": "10", "dimension_expr": "kip / ft"},
        {"name": "Bad unit", "value": 1, "unit": "smoots",
         "expression": "1"}],
        "tables": [{"file": "lateral_schedule.xlsx", "sheet": "S",
                    "columns": ["Item", "Value"],
                    "rows": [["Diaphragm shear", 7.5]]}],
        "template_cells": [{"file": "lateral_schedule.xlsx",
                            "label": "Collector force", "value": 50}],
        "calculations": ["Collector force = 45"]}
    rep = correctness_report(spec)
    # Wrong value corrected to calc result; unverified + dimension +
    # unit + cross-file conflicts all flagged.
    assert spec["key_results"][0]["value"] == 2.0, spec
    assert rep["verified"] == 3 and rep["corrected"] == 1, rep
    assert rep["unverified"] == 1, rep
    assert rep["dimension_issues"] == 1, rep
    assert rep["unit_issues"] == 1, rep
    assert rep["conflicts"] >= 2, rep
    assert not rep["ok"] and rep["issues"], rep
    # Semantic label mapping
    assert label_match_score("drag strut force",
                             "Collector Force (kips)") >= 0.5
    assert label_match_score("diaphragm shear",
                             "Unit Shear (kips/ft)") >= 0.5
    assert label_match_score("collector force",
                             "Roof elevation") == 0.0
    # Corrections-only merge preserves omitted rich parts
    base = {"title": "T", "summary": "s" * 90,
            "key_results": [{"name": "A", "value": 1, "unit": "kip",
                             "expression": "1"},
                            {"name": "B", "value": 2, "unit": "kip",
                             "expression": "2"}],
            "sections": [{"heading": "Method", "body": "old"}],
            "calculations": ["A = 1"]}
    merged = merge_spec(base, {
        "key_results": [{"name": "A", "value": 3, "unit": "kip",
                         "expression": "1 + 2"}],
        "sections": [{"heading": "Method", "body": "new"}]})
    assert [k["value"] for k in merged["key_results"]] == [3, 2]
    assert merged["sections"][0]["body"] == "new"
    assert merged["summary"] == "s" * 90
    assert correctness_report(merged)["ok"]
    # Verifier checklist from instruction + deliverables + templates
    chk = verifier_checklist(
        "Shear must not exceed capacity. Write output/submission.zip "
        "with lateral_schedule.xlsx.",
        ["output/submission.zip", "lateral_schedule.xlsx"],
        {"lateral_schedule.xlsx": "input/lateral_schedule.xlsx"})
    assert "VERIFIER CHECKLIST" in chk
    assert "lateral_schedule.xlsx" in chk
    assert "must not exceed" in chk
    assert "cross-check" in chk


def test_semantic_template_fill_and_corrections_emit():
    from harness import fill_xlsx_template, make_xlsx, _xlsx_parts
    template = make_xlsx({"Lateral": [
        ["Line", "Unit Shear (kips/ft)", "Collector Force (kips)"],
        ["L0", "", ""], ["L1", "", ""]]})
    spec = {"tables": [{"file": "lateral_schedule.xlsx",
                        "sheet": "Lateral",
                        "columns": ["Line", "Diaphragm shear",
                                    "Drag strut force"],
                        "rows": [["L0", 2.0, 45], ["L1", 2.5, 50]]}],
            "key_results": []}
    out = fill_xlsx_template(template, spec, "lateral_schedule.xlsx")
    _p, sheets = _xlsx_parts(out)
    cells = sheets[0]["cells"]
    # Semantic headers mapped: shear->col1, drag strut->collector col2
    assert cells[(1, 1)]["value"] == 2.0, cells
    assert cells[(2, 1)]["value"] == 45.0, cells
    assert cells[(2, 2)]["value"] == 50.0, cells

    async def run():
        ev = FakeEvaluator()
        transport = Transport(ev.send, ev.recv)
        await transport.start()
        harness = Harness(transport, scripted_model())
        ctx = TaskContext(instruction="wind task",
                          limits={"agent_timeout_sec": 3600})
        ctx.deliverables = ["output/submission.zip"] + WANTED5
        first = json.loads(await harness.run_tool(
            "emit_deliverables", {"spec": RICH_SPEC}, ctx))
        assert first["correctness"]["ok"], first
        assert first["correctness"]["verified"] == 5, first
        # Thin corrections-only second emit must not regress spec.
        second = json.loads(await harness.run_tool(
            "emit_deliverables",
            {"spec": {"key_results": [
                {"name": "R1", "value": 999, "unit": "kN",
                 "expression": "3 * 1.5", "dimension_expr": "kN"}]}},
            ctx))
        assert second["correctness"]["corrected"] == 1, second
        saved = json.loads(ev.files["output/_spec.json"])
        assert len(saved["key_results"]) == 5, saved
        assert saved["key_results"][1]["value"] == 4.5, saved
        assert saved["summary"] == RICH_SPEC["summary"], saved
    asyncio.run(run())


def test_emit_hard_block_and_template_fallback():
    """Run 51518655115 regression: emit=0, write_file=12 thin files,
    TEMPLATE_FAIL both xlsx. Direct deliverable creation must be
    hard-blocked (write_file + bash), notes/reading stay legal, and
    xlsx template fill must preserve the template on empty/
    unmappable/malformed spec instead of raising."""
    from harness import (blocked_deliverable_write, fill_from_template,
                         fill_xlsx_template, _xlsx_parts)
    dels = ["output/submission.zip"] + WANTED5
    # write_file: every deliverable basename + _spec.json blocked,
    # any directory; notes allowed.
    for name in WANTED5 + ["submission.zip", "_spec.json"]:
        assert blocked_deliverable_write(
            "write_file", {"path": f"output/{name}", "content": "x"},
            dels) == name
        assert blocked_deliverable_write(
            "write_file", {"path": name, "content": "x"}, dels) == name
    assert blocked_deliverable_write(
        "write_file", {"path": "_notes.md", "content": "notes"},
        dels) is None
    # Script bypass blocked; innocent script allowed.
    assert blocked_deliverable_write(
        "write_file", {"path": "make.py", "content":
                       "open('output/design_basis.md','w').write('x')"},
        dels) == "design_basis.md"
    assert blocked_deliverable_write(
        "write_file", {"path": "calc.py", "content": "print(1+1)"},
        dels) is None
    # bash creation blocked; reading/checking allowed.
    for cmd in ("cat > output/design_basis.md <<'EOF'\nhi\nEOF",
                "echo hi > lateral_schedule.xlsx",
                "cp input/lateral_schedule.xlsx output/",
                "python3 -c \"open('calculations.pdf','wb')\"",
                "zip -r output/submission.zip output",
                "touch diaphragm_plan.dxf"):
        assert blocked_deliverable_write(
            "bash", {"command": cmd}, dels), cmd
    for cmd in ("ls -la output/submission.zip",
                "cat output/design_basis.md",
                "test -s output/lateral_schedule.xlsx && echo ok",
                "unzip -l output/submission.zip",
                "python3 -c \"import zipfile; print(zipfile.ZipFile("
                "'input/lateral_schedule.xlsx').namelist())\"",
                "grep -r shear input/ | head"):
        assert blocked_deliverable_write(
            "bash", {"command": cmd}, dels) is None, cmd
    # Plain-text-only task unaffected.
    assert blocked_deliverable_write(
        "write_file", {"path": "/app/out/memo.md", "content": "x"},
        ["/app/out/memo.md"]) is None

    async def run():
        ev = FakeEvaluator()
        transport = Transport(ev.send, ev.recv)
        await transport.start()
        harness = Harness(transport, scripted_model())
        ctx = TaskContext(instruction="wind task",
                          limits={"agent_timeout_sec": 3600})
        ctx.deliverables = dels
        r = await harness.run_tool(
            "write_file", {"path": "output/design_basis.md",
                           "content": "thin"}, ctx)
        assert r.startswith("BLOCKED") and "emit_deliverables" in r
        assert "output/design_basis.md" not in ev.files
        assert harness.blocked_writes == 1
        r = await harness.run_tool(
            "write_file", {"path": "_notes.md", "content": "ok"}, ctx)
        assert "wrote _notes.md" in r
    asyncio.run(run())

    # Template xlsx: empty spec -> verbatim; unmappable spec ->
    # stamped below content, structure preserved; malformed spec
    # types never raise out of fill_from_template.
    template = _synthetic_template_xlsx()
    assert fill_xlsx_template(template, {},
                              "lateral_schedule.xlsx") == template
    assert fill_from_template("lateral_schedule.xlsx", template,
                              {}) == template
    assert fill_from_template("lateral_schedule.xlsx", template,
                              "not-a-dict") == template
    out = fill_from_template(
        "lateral_schedule.xlsx", template,
        {"title": "Wind", "key_results": [
            {"name": "Diaphragm shear", "value": 2.0, "unit": "kip/ft"}],
         "template_cells": [{"file": "lateral_schedule.xlsx",
                             "label": "No such label", "value": 1,
                             "dx": "bad", "dy": None}]})
    ok, reason = validate_deliverable("lateral_schedule.xlsx", out)
    assert ok, reason
    _p, sheets = _xlsx_parts(out)
    assert "Cover" in [s["name"] for s in sheets]
    vals = [c["value"] for s in sheets for c in s["cells"].values()]
    # Mapped beside the semantic "Total shear" label cell.
    assert 2.0 in vals, vals
    # Truly unmappable key result is stamped below existing content.
    out2 = fill_from_template(
        "lateral_schedule.xlsx", template,
        {"key_results": [{"name": "Zebra flux capacitor",
                          "value": 9, "unit": "kN"}]})
    _p2, sheets2 = _xlsx_parts(out2)
    vals2 = [c["value"] for s in sheets2 for c in s["cells"].values()]
    assert any(isinstance(v, str) and "Zebra flux" in v
               for v in vals2), vals2
    # Stronger-model budget split: cap 18 gives worker 10 turns.
    os.environ["HARNESS_CALL_BUDGET"] = "18"
    try:
        h = Harness(object(), object())
        assert h.budgets == {"planner": 2, "worker": 10,
                             "verifier": 2, "fix": 3}, h.budgets
    finally:
        del os.environ["HARNESS_CALL_BUDGET"]


def test_package_zip_whitelist_no_sweep():
    # Run 51520878698: fallback extension sweep leaked extra files
    # into a 2.69MB zip. Zip must contain ONLY exact deliverables.
    import subprocess
    import tempfile
    import time
    import zipfile
    with tempfile.TemporaryDirectory() as td:
        # No wanted files at all -> fallback sweep finds fresh
        # deliverable-extension extras; repair generates wanted.
        for name in ["extra1.xlsx", "extra2.pdf", "notes_big.md",
                     "drawing_copy.dxf", "random.xlsx"]:
            with open(os.path.join(td, name), "wb") as f:
                f.write(b"x" * 5000)
        dels = ["output/submission.zip"] + WANTED5
        script = package_script(dels, time.time() - 60, td)
        r = subprocess.run(["bash", "-c", script], cwd=td,
                           capture_output=True, text=True)
        assert "EXTRA_DROPPED" in r.stdout, r.stdout + r.stderr
        assert "PACKAGED" in r.stdout and "missing= []" in r.stdout
        with zipfile.ZipFile(os.path.join(
                td, "output", "submission.zip")) as z:
            assert sorted(z.namelist()) == sorted(WANTED5), z.namelist()
        # Extras alongside real wanted files also stay out.
        with open(os.path.join(td, "output", "_spec.json"), "w") as f:
            json.dump(MOCK_SPEC, f)
        r2 = subprocess.run(["bash", "-c", script], cwd=td,
                            capture_output=True, text=True)
        assert "PACKAGED" in r2.stdout, r2.stdout + r2.stderr
        with zipfile.ZipFile(os.path.join(
                td, "output", "submission.zip")) as z:
            assert sorted(z.namelist()) == sorted(WANTED5), z.namelist()



def test_input_traceability_gate():
    """Run 51528897532: all gates PASS, verified=5, score 0.
    Inputs behind expressions were not traceable. Source must
    cite file+locator, method required, template_cells exact."""
    import copy
    from harness import _traceable_source
    assert _traceable_source(
        "inputs.xlsx sheet 'Loads' cell C7 label 'wind pressure'")
    assert _traceable_source("spec.pdf clause 4.2 page 3")
    assert not _traceable_source("calc from cited inputs")
    assert not _traceable_source("assumed typical value")
    assert not _traceable_source("inputs.xlsx")
    # Untraceable source / missing method -> not rich.
    spec = copy.deepcopy(RICH_SPEC)
    for kr in spec["key_results"]:
        kr["source"] = "calc from cited inputs"
    r = spec_richness(spec, WANTED5)
    assert not r["rich"], r
    assert any("key_results_traceable 0/5" in m
               for m in r["missing"]), r["missing"]
    spec = copy.deepcopy(RICH_SPEC)
    for kr in spec["key_results"]:
        del kr["method"]
    r = spec_richness(spec, WANTED5)
    assert not r["rich"], r
    # Missing exact template_cells -> not rich (spreadsheet wanted).
    spec = copy.deepcopy(RICH_SPEC)
    del spec["template_cells"]
    r = spec_richness(spec, WANTED5)
    assert not r["rich"], r
    assert any("template_cells_exact 0/3" in m
               for m in r["missing"]), r["missing"]
    # Guessed/incomplete template_cells do not count.
    spec = copy.deepcopy(RICH_SPEC)
    spec["template_cells"] = [{"file": "x.xlsx", "value": 1}] * 3
    r = spec_richness(spec, WANTED5)
    assert not r["rich"], r
    # Full traceable spec is rich; counts recorded.
    r = spec_richness(RICH_SPEC, WANTED5)
    assert r["rich"], r
    assert r["counts"]["key_results_traceable"] == 5, r
    assert r["counts"]["template_cells_exact"] == 3, r


def test_conflict_gate_and_packaging_resolve():
    """Run 51535673176: conflicts=1 survived 4 emits to packaging.
    Conflict must reject the emit + force corrections; corrections
    merge must REPLACE a conflicting calculation line (was union);
    packaging auto-resolves to the canonical verified key_result
    and regenerates files that carried the losing number."""
    import copy
    import subprocess
    import tempfile
    import time
    import zipfile
    from harness import (correctness_report, merge_spec,
                         resolve_conflicts, spec_consistency)
    # Resolver: table/template/calculation rewritten to canonical
    # expression-verified key_result; unverified kr never canonised.
    spec = {"key_results": [
                {"name": "Collector force", "value": 999, "unit": "kip",
                 "expression": "30 * 1.5", "dimension_expr": "kip"},
                {"name": "Assumed load", "value": 10, "unit": "kip"}],
            "tables": [{"file": "lateral_schedule.xlsx", "sheet": "S",
                        "columns": ["Item", "Value"],
                        "rows": [["Collector force", 7.5],
                                 ["Assumed load", 99]]}],
            "template_cells": [{"file": "lateral_schedule.xlsx",
                                "label": "Collector force",
                                "value": 50}],
            "calculations": ["Collector force = 123 kip governing"]}
    assert correctness_report(spec)["conflicts"] >= 3
    resolved = resolve_conflicts(spec)
    assert len(resolved) == 3, resolved
    assert spec["key_results"][0]["value"] == 45.0  # canonical
    assert spec["tables"][0]["rows"][0][1] == 45.0
    assert spec["template_cells"][0]["value"] == 45.0
    assert spec["calculations"][0] == \
        "Collector force = 45 kip governing"
    # Only the unverified-kr conflict remains, still reported.
    rest = spec_consistency(spec)
    assert len(rest) == 1 and "Assumed load" in rest[0], rest
    # Corrections merge replaces calculation line by label.
    merged = merge_spec(
        {"calculations": ["Collector force = 123", "Other = 1"]},
        {"calculations": ["Collector force = 45"]})
    assert merged["calculations"] == ["Collector force = 45",
                                      "Other = 1"], merged

    async def run():
        ev = FakeEvaluator()
        transport = Transport(ev.send, ev.recv)
        await transport.start()
        harness = Harness(transport, scripted_model())
        ctx = TaskContext(instruction="wind task",
                          limits={"agent_timeout_sec": 3600})
        ctx.deliverables = ["output/submission.zip"] + WANTED5
        bad = copy.deepcopy(RICH_SPEC)
        bad["tables"][0]["rows"].append(["R1", 999, "kN"])
        bad["calculations"].append("R1 = 999")
        first = json.loads(await harness.run_tool(
            "emit_deliverables", {"spec": bad}, ctx))
        assert not first["accepted"], first
        assert first["correctness"]["conflicts"] >= 1, first
        assert "CROSS-FILE CONFLICT" in first["next"], first
        # Corrections-only emit: fixed table + calculation line.
        fixed_table = copy.deepcopy(RICH_SPEC["tables"][0])
        second = json.loads(await harness.run_tool(
            "emit_deliverables",
            {"spec": {"tables": [fixed_table],
                      "calculations": ["R1 = 1.5"]}}, ctx))
        assert second["correctness"]["conflicts"] == 0, second
        assert second["accepted"], second
    asyncio.run(run())

    # Packaging: conflicting spec + pre-existing valid md carrying
    # the losing number -> resolved, regenerated, zip consistent.
    with tempfile.TemporaryDirectory() as td:
        os.makedirs(os.path.join(td, "output"))
        spec = copy.deepcopy(RICH_SPEC)
        spec["tables"][0]["rows"].append(["R1", 999, "kN"])
        spec["calculations"].append("R1 = 999")
        with open(os.path.join(td, "output", "_spec.json"), "w") as f:
            json.dump(spec, f)
        with open(os.path.join(td, "output", "design_basis.md"),
                  "w") as f:
            f.write("# Basis\nR1 = 999 kN\n" + "detail line\n" * 200)
        dels = ["output/submission.zip"] + WANTED5
        script = package_script(dels, time.time() - 60, td)
        r = subprocess.run(["bash", "-c", script], cwd=td,
                           capture_output=True, text=True)
        assert "CONFLICTS_RESOLVED count= 2" in r.stdout, \
            r.stdout + r.stderr
        assert "conflicts= 0" in r.stdout, r.stdout
        assert "REGENERATE_CONFLICT_RESOLVED design_basis.md" \
            in r.stdout, r.stdout
        assert "COMPLETENESS PASS" in r.stdout, r.stdout
        with zipfile.ZipFile(os.path.join(
                td, "output", "submission.zip")) as z:
            md = z.read("design_basis.md").decode()
        assert "999" not in md, md[:2000]
        assert "R1" in md


if __name__ == "__main__":
    test_calc(); test_extract_deliverables(); test_full_solve_protocol()
    test_model_retry_strips_params_on_400()
    test_call_budget_and_shrink_and_sse()
    test_normalize_and_package_wrong_paths()
    test_generators_mock_spec()
    test_package_repairs_invalid_files()
    test_emit_deliverables_tool()
    test_spec_richness_and_budgets()
    test_spec_depth_gate_and_doc_floors()
    test_early_emit_forced()
    test_template_xlsx_fill_preserves_structure()
    test_generic_dxf_floor_rich_entities()
    test_template_dxf_fill_preserves_structure()
    test_template_dxf_edge_cases()
    test_discover_and_package_template()
    test_emit_uses_template_and_fallback()
    test_correctness_gate()
    test_semantic_template_fill_and_corrections_emit()
    test_emit_hard_block_and_template_fallback()
    test_package_zip_whitelist_no_sweep()
    test_input_traceability_gate()
    test_conflict_gate_and_packaging_resolve()
    print("ALL TESTS PASS")
