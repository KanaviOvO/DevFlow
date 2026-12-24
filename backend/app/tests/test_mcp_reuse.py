import asyncio
import sys
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.services.mcp_client import McpClientError, McpSessionError, StdioMcpClient


ENDER = r"""
import json,os,sys,time
for line in sys.stdin:
    msg=json.loads(line)
    if "id" not in msg:continue
    i,method=msg["id"],msg["method"]
    args=msg.get("params",{}).get("arguments",{})
    if args.get("command")=="exit":sys.exit(0)
    if args.get("command")=="timeout":time.sleep(1)
    if args.get("command")=="id":i+=1
    print(json.dumps({"jsonrpc":"2.0","id":i,"result":{"pid":os.getpid(),"args":args}}),flush=True)
"""


def child(reuse=True, timeout=4):
    return StdioMcpClient(sys.executable, ["-u", "-c", ENDER], reuse=reuse, timeout=timeout)


@pytest.mark.asyncio
async def test_serial_concurrent_calls_share_process_without_crossing_responses():
    client = child()
    try:
        results = await asyncio.gather(*(client.call_tool("test", {"index": i}) for i in range(6)))
        assert len({row["pid"] for row in results}) == client.process_starts == 1
        assert [row["args"]["index"] for row in results] == list(range(6))
        process = client._process
    finally:
        await client.aclose()
    assert process.returncode is not None
    with pytest.raises(McpClientError, match="closed"):
        await client.call_tool("test", {})


@pytest.mark.asyncio
@pytest.mark.parametrize("mode,error", [("exit", "closed stdout"), ("timeout", "timed out"), ("id", "ID")])
async def test_stream_failure_discards_without_replaying_and_next_call_rebuilds(mode, error):
    client = child(timeout=4)
    try:
        first = await client.call_tool("test", {})
        process = client._process
        client.timeout = 0.15 if mode == "timeout" else 4
        with pytest.raises(McpSessionError, match=error):
            await client.call_tool("test", {"command": mode})
        assert client.process_starts == 1 and process.returncode is not None
        client.timeout = 4
        second = await client.call_tool("test", {"command": "independent"})
        assert client.process_starts == 2 and second["pid"] != first["pid"]
    finally:
        await client.aclose()


def test_app_lifetimes_use_different_loop_owners_and_close_children(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import create_app
    from app.core.config import settings
    monkeypatch.setattr(settings, "auto_sync_enabled", False)
    monkeypatch.setattr(settings, "milvus_enabled", False)
    app = create_app()
    assert not app.router.on_startup and not app.router.on_shutdown
    previous = None
    for _ in range(2):
        with TestClient(app) as client:
            manager = app.state.memory_mcp
            assert manager.process_starts == 0
            inspected = client.portal.call(manager.inspect_server)
            assert "devflow_get_thread_context" in [tool["name"] for tool in inspected["tools"]]
            process = manager._process
            if previous is not None:
                assert manager is not previous and manager._loop is not previous._loop
        assert app.state.memory_mcp is None and process.returncode is not None
        previous = manager


@pytest.mark.asyncio
async def test_shared_transport_is_given_only_server_resolved_scope():
    from app.api.routes.chat import _build_conversation_tools
    repo_id, conv_id = uuid4(), uuid4()
    class Recorder:
        async def call_tool(self, name, args):
            assert args["repo_id"] == str(repo_id) and args["conversation_id"] == str(conv_id)
            return {"content":[{"type":"text","text":"from actual scope"}]}
    tools = _build_conversation_tools(SimpleNamespace(id=repo_id), SimpleNamespace(id=conv_id), None,
                                      mcp_client=Recorder())
    result = await tools["devflow_get_thread_context"]({"repo_id": str(uuid4()), "conversation_id": str(uuid4())}, {})
    assert result["answer"] == "from actual scope"


def test_lifespan_awaits_background_sync_cancellation(monkeypatch):
    import threading
    from fastapi.testclient import TestClient
    from app import main

    started, finished = threading.Event(), threading.Event()

    async def sync_loop():
        started.set()
        try:
            await asyncio.Future()
        finally:
            finished.set()

    monkeypatch.setattr(main.settings, "auto_sync_enabled", True)
    monkeypatch.setattr(main.settings, "milvus_enabled", False)
    monkeypatch.setattr(main, "periodic_repo_sync_loop", sync_loop)
    app = main.create_app()
    with TestClient(app):
        assert started.wait(2)
        task = app.state.repo_sync_task
        assert task is not None and not task.done()
    assert finished.is_set() and task.cancelled()
    assert app.state.memory_mcp is None and app.state.repo_sync_task is None
