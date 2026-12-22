"""WebSocket server for the PLE competition protocol.

Evaluator connects to 0.0.0.0:$PORT, sends one `task` frame; we run the
harness and always finish with `done` (including on cancel/error).
Requires: websockets (pinned in requirements.txt).
"""
from __future__ import annotations

import asyncio
import json
import os

from harness import Harness, ModelClient, TaskContext, Transport


async def handle(ws):
    first = json.loads(await ws.recv())
    if first.get("type") != "task":
        await ws.send(json.dumps({"type": "error",
                                  "message": f"expected task frame, got {first.get('type')}"}))
        return
    transport = Transport(ws.send, ws.recv)
    await transport.start()
    ctx = TaskContext(instruction=first.get("instruction", ""),
                      workdir=first.get("workdir", "/app"),
                      limits=first.get("limits") or {},
                      mcp_servers=first.get("mcp_servers") or [])
    harness = Harness(transport, ModelClient())
    try:
        summary = await asyncio.wait_for(
            harness.solve(ctx), timeout=max(ctx.remaining() - 30, 30))
    except Exception as exc:  # noqa: BLE001 - done beats silence (score 0)
        summary = f"Harness stopped early ({exc}); deliverables on disk as written."
    try:
        await ws.send(json.dumps({"type": "done", "final_message": summary}))
    except Exception:  # noqa: BLE001 - socket may already be closed
        pass


async def main():
    import websockets
    port = int(os.environ.get("PORT", "8000"))
    async with websockets.serve(handle, "0.0.0.0", port,
                                max_size=16 * 1024 * 1024):
        await asyncio.Future()


if __name__ == "__main__":
    asyncio.run(main())
