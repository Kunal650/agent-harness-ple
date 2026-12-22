"""Deterministic OpenAI-compatible stub model for CI pipeline validation.

NOT a real model and NOT a score. It scripts planner/worker/verifier turns
based on the role marker in the system prompt, so the full harness protocol
(exec/read/write frames, usage frames, done) can be exercised end-to-end
with a synthetic task and zero gated data.
"""
from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, HTTPServer


def _tool_call(cid, name, args):
    return {"id": cid, "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)}}


def _reply(content="", tool_calls=None):
    msg = {"role": "assistant", "content": content}
    if tool_calls:
        msg["tool_calls"] = tool_calls
    return {
        "id": "mock-1", "object": "chat.completion", "model": "mock",
        "choices": [{"index": 0, "message": msg, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 100, "completion_tokens": 20,
                  "prompt_tokens_details": {"cached_tokens": 0}},
    }


def scripted(messages):
    system = messages[0].get("content", "") if messages else ""
    tool_results = [m for m in messages if m.get("role") == "tool"]
    n = len(tool_results)
    blob = json.dumps(messages)
    # Kit model-connectivity probe.
    if "Reply with the word OK" in blob:
        return _reply("OK")
    # Kit MCP stage: call secret_word, write returned word to /app/mcp.txt.
    if "secret_word" in blob:
        if "Role: PLANNER" in system:
            return _reply("Plan: call MCP secret_word, write word to "
                          "/app/mcp.txt, verify by read-back.")
        if "Role: VERIFIER" in system:
            if n == 0:
                return _reply(tool_calls=[_tool_call(
                    "v1", "read_file", {"path": "/app/mcp.txt"})])
            return _reply("PASS - mcp.txt present.")
        if "fixing verifier" in system:
            return _reply("No fixes needed (mock).")
        if n == 0:
            return _reply(tool_calls=[_tool_call(
                "w1", "mcp_call", {"server": "apps", "name": "secret_word",
                                   "arguments": {}})])
        if n == 1:
            import re
            m = re.search(r"MCP-[A-F0-9]+", blob)
            word = m.group(0) if m else "MCP-UNKNOWN"
            return _reply(tool_calls=[_tool_call(
                "w2", "write_file",
                {"path": "/app/mcp.txt", "content": word + "\n"})])
        return _reply("Deliverable: /app/mcp.txt from MCP secret_word.")
    # Kit smoke stage: /app/hello.txt containing exactly HELLO.
    if "hello.txt" in blob and "HELLO" in blob:
        if "Role: PLANNER" in system:
            return _reply("Plan: write HELLO to /app/hello.txt, verify.")
        if "Role: VERIFIER" in system:
            if n == 0:
                return _reply(tool_calls=[_tool_call(
                    "v1", "read_file", {"path": "/app/hello.txt"})])
            return _reply("PASS - hello.txt present.")
        if "fixing verifier" in system:
            return _reply("No fixes needed (mock).")
        if n == 0:
            return _reply(tool_calls=[_tool_call(
                "w1", "write_file",
                {"path": "/app/hello.txt", "content": "HELLO\n"})])
        return _reply("Deliverable: /app/hello.txt containing HELLO.")
    if "Role: PLANNER" in system:
        if n == 0:
            return _reply(tool_calls=[_tool_call(
                "p1", "bash", {"command": "ls -la /app"})])
        return _reply("Plan: deliverable /app/hello.txt and /app/memo.md; "
                      "method calc then write; verify by read-back.")
    if "Role: VERIFIER" in system:
        if n == 0:
            return _reply(tool_calls=[_tool_call(
                "v1", "read_file", {"path": "/app/hello.txt"})])
        return _reply("PASS - deliverables present, values verified.")
    if "fixing verifier" in system:
        return _reply("No fixes needed (mock).")
    # Worker
    if n == 0:
        return _reply(tool_calls=[_tool_call(
            "w1", "calc", {"expression": "10", "from_unit": "kip",
                           "to_unit": "kN"})])
    if n == 1:
        return _reply(tool_calls=[_tool_call(
            "w2", "write_file",
            {"path": "/app/hello.txt",
             "content": "hello from mock pipeline\n"})])
    if n == 2:
        return _reply(tool_calls=[_tool_call(
            "w3", "write_file",
            {"path": "/app/memo.md",
             "content": "# Mock memo\n10 kip = 44.48 kN (calc tool).\n"})])
    return _reply("Deliverables: /app/hello.txt, /app/memo.md. "
                  "Method: calc + write (mock pipeline validation).")


class Handler(BaseHTTPRequestHandler):
    def do_POST(self):  # noqa: N802
        length = int(self.headers.get("Content-Length", 0))
        payload = json.loads(self.rfile.read(length) or b"{}")
        body = json.dumps(scripted(payload.get("messages", []))).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):  # noqa: N802
        body = b'{"data":[{"id":"mock"}]}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):  # keep CI logs clean
        pass


if __name__ == "__main__":
    HTTPServer(("0.0.0.0", 18080), Handler).serve_forever()
