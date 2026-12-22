"""Synthetic evaluator for CI: speaks the competition protocol to serve.py.

Uses an invented task (no gated/dev data), a temp dir as the task container
filesystem, and asserts: done frame, deliverable files written, usage frames
reported. Prints a sanitized summary only; uploads nothing.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import subprocess
import sys
import tempfile

import websockets

TASK = ("Synthetic CI task. Write /app/hello.txt and /app/memo.md. "
        "Convert 10 kip to kN with the calc tool and state it in the memo.")


async def main() -> int:
    uri = sys.argv[1] if len(sys.argv) > 1 else "ws://127.0.0.1:18081"
    workdir = tempfile.mkdtemp(prefix="mock-task-")
    frames = []
    ws = None
    for attempt in range(20):  # serve container may still be starting
        try:
            ws = await websockets.connect(uri, max_size=16 * 1024 * 1024)
            break
        except Exception:
            if attempt == 19:
                raise
            await asyncio.sleep(2)
    async with ws:
        await ws.send(json.dumps({
            "type": "task", "instruction": TASK, "workdir": "/app",
            "limits": {"agent_timeout_sec": 600, "exec_timeout_sec": 60,
                       "max_output_bytes": 100000,
                       "max_write_bytes": 10000000},
            "mcp_servers": []}))
        while True:
            frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=300))
            frames.append(frame.get("type"))
            if frame["type"] == "done":
                final = frame.get("final_message", "")
                break
            if frame["type"] in ("log", "usage"):
                continue
            if frame["type"] == "exec":
                # Only the mock's own ls runs; map /app to the temp dir.
                cmd = frame["command"].replace("/app", workdir)
                proc = subprocess.run(["bash", "-c", cmd], capture_output=True,
                                      text=True, timeout=60)
                result = {"type": "result", "id": frame["id"],
                          "exit_code": proc.returncode,
                          "output": (proc.stdout + proc.stderr)[:5000],
                          "truncated": False, "timed_out": False}
            elif frame["type"] == "write_file":
                rel = frame["path"].removeprefix("/app/").lstrip("/")
                path = os.path.join(workdir, rel)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                data = base64.b64decode(frame["content_b64"])
                with open(path, "wb") as fh:
                    fh.write(data)
                result = {"type": "result", "id": frame["id"], "ok": True,
                          "size": len(data)}
            elif frame["type"] == "read_file":
                rel = frame["path"].removeprefix("/app/").lstrip("/")
                path = os.path.join(workdir, rel)
                if os.path.exists(path):
                    data = open(path, "rb").read()
                    result = {"type": "result", "id": frame["id"], "ok": True,
                              "content_b64": base64.b64encode(data).decode(),
                              "size": len(data), "truncated": False}
                else:
                    result = {"type": "result", "id": frame["id"], "ok": False,
                              "error": "not found"}
            else:
                result = {"type": "result", "id": frame.get("id", ""),
                          "ok": False, "error": "unsupported in mock"}
            await ws.send(json.dumps(result))

    hello = os.path.join(workdir, "hello.txt")
    memo = os.path.join(workdir, "memo.md")
    assert os.path.exists(hello), "hello.txt missing"
    assert os.path.exists(memo), "memo.md missing"
    assert "44.48" in open(memo).read(), "calc value missing in memo"
    assert frames.count("usage") >= 3, f"usage frames: {frames}"
    assert "Verifier: PASS" in final, f"final_message: {final[:200]}"
    print(json.dumps({
        "mock_pipeline": "PASS (pipeline validation only, not a score)",
        "frames": {t: frames.count(t) for t in sorted(set(frames))},
        "deliverables": ["hello.txt", "memo.md"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
