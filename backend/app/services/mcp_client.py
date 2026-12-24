import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from app.core.config import settings


class McpClientError(RuntimeError):
    pass


class McpSessionError(McpClientError):
    """The child stream is no longer trustworthy."""


class StdioMcpClient:
    def __init__(
        self, command: str | None = None, args: list[str] | None = None, cwd: str | None = None,
        *, reuse: bool = False, timeout: float = 30.0,
    ) -> None:
        backend_root = Path(__file__).resolve().parents[2]
        self.command = command or sys.executable
        self.args = args if args is not None else [str(backend_root / "app" / "mcp" / "memory_server.py")]
        self.cwd = cwd or str(backend_root)
        self.reuse, self.timeout = reuse, timeout
        self._next_id = 1
        self._loop = None
        self._lock = None
        self._process = None
        self._hello: dict[str, Any] = {}
        self._closed = False
        self.process_starts = 0

    def _session_lock(self) -> asyncio.Lock:
        loop = asyncio.get_running_loop()
        if self._loop is None:
            self._loop = loop
            self._lock = asyncio.Lock()
        if self._loop is not loop:
            raise McpClientError("MCP session belongs to a different event loop")
        return self._lock

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        _, result = await self._exchange("tools/call", {"name": name, "arguments": arguments})
        return result

    async def inspect_server(self) -> dict[str, Any]:
        hello, result = await self._exchange("tools/list", {})
        return {"initialize": hello, "tools": result.get("tools") or []}

    async def _open(self):
        process = await self._start()
        self.process_starts += 1
        try:
            hello = await self._initialize(process)
            await self._notify(process, "notifications/initialized", {})
            return process, hello
        except BaseException:
            await self._stop(process)
            raise

    async def _exchange(self, method, params):
        if not self.reuse:
            if self._closed:
                raise McpClientError("MCP client is closed")
            process, hello = await self._open()
            try:
                return hello, await self._request(process, method, params)
            finally:
                await self._stop(process)
        async with self._session_lock():
            if self._closed:
                raise McpClientError("MCP client is closed")
            if self._process is not None and self._process.returncode is not None:
                await self._discard()
            if self._process is None:
                self._process, self._hello = await self._open()
            try:
                return self._hello, await self._request(self._process, method, params)
            except (McpSessionError, asyncio.CancelledError):
                # The next stdout line may belong to a cancelled or timed-out call.
                # No automatic replay: the next independent request starts fresh.
                await self._discard()
                raise

    async def _discard(self):
        process, self._process = self._process, None
        self._hello = {}
        if process is not None:
            await self._stop(process)

    async def aclose(self) -> None:
        if self._closed:
            return
        if self.reuse:
            async with self._session_lock():
                self._closed = True
                await self._discard()
        else:
            self._closed = True

    async def _initialize(self, process: asyncio.subprocess.Process) -> dict[str, Any]:
        return await self._request(
            process,
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "devflow-web-agent", "version": "0.1.0"},
            },
        )

    async def _start(self) -> asyncio.subprocess.Process:
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["DATABASE_URL"] = settings.database_url
        env.setdefault("AUTO_SYNC_ENABLED", "false")
        process = await asyncio.create_subprocess_exec(
            self.command,
            *self.args,
            cwd=self.cwd,
            env=env,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            limit=512 * 1024,
        )
        return process

    async def _notify(self, process: asyncio.subprocess.Process, method: str, params: dict[str, Any]) -> None:
        try:
            await asyncio.wait_for(self._write(process, {"jsonrpc": "2.0", "method": method, "params": params}),
                                   timeout=self.timeout)
        except (OSError, TimeoutError) as exc:
            raise McpSessionError(f"MCP notification failed: {method}") from exc

    async def _request(self, process: asyncio.subprocess.Process, method: str, params: dict[str, Any]) -> dict[str, Any]:
        request_id = self._next_id
        self._next_id += 1
        if process.stdout is None:
            raise McpSessionError("MCP process has no stdout")
        try:
            async with asyncio.timeout(self.timeout):
                await self._write(process, {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params})
                line = await process.stdout.readline()
        except TimeoutError as exc:
            raise McpSessionError(f"MCP request timed out: {method}") from exc
        except (OSError, ValueError) as exc:
            raise McpSessionError(f"MCP stream failed: {method}") from exc
        if not line:
            raise McpSessionError("MCP server closed stdout")
        try:
            response = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise McpSessionError(f"MCP server returned invalid JSON for {method}") from exc
        if (not isinstance(response, dict) or response.get("jsonrpc") != "2.0"
                or type(response.get("id")) is not int or response["id"] != request_id):
            raise McpSessionError(f"MCP response ID or protocol mismatch for {method}")
        if "error" in response:
            error = response["error"]
            raise McpClientError(str(error.get("message") if isinstance(error, dict) else error))
        result = response.get("result")
        if not isinstance(result, dict):
            raise McpSessionError(f"MCP response has no object result for {method}")
        return result

    async def _write(self, process: asyncio.subprocess.Process, payload: dict[str, Any]) -> None:
        if process.stdin is None:
            raise McpClientError("MCP process has no stdin")
        process.stdin.write((json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8"))
        await process.stdin.drain()

    async def _stop(self, process: asyncio.subprocess.Process) -> None:
        if process.stdin is not None:
            process.stdin.close()
        if process.returncode is not None:
            await process.wait()
            return
        try:
            await asyncio.wait_for(process.wait(), 0.5)
            return
        except TimeoutError:
            pass
        try:
            process.terminate()
        except ProcessLookupError:
            pass
        try:
            await asyncio.wait_for(process.wait(), 0.5)
        except TimeoutError:
            try:
                process.kill()
            except ProcessLookupError:
                pass
            await process.wait()
