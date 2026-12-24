"""Bounded, offline comparison of stdio one-shot versus a warm serialized session."""
import argparse
import asyncio
import json
import math
import os
from pathlib import Path
from statistics import median
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]


async def measure(client, count, concurrency, arguments):
    pool = asyncio.Semaphore(concurrency)
    starts = client.process_starts

    async def call():
        async with pool:
            started = perf_counter()
            result = await client.call_tool("devflow_get_thread_context", arguments)
            assert any(part.get("type") == "text" and "fixture/orders" in part.get("text", "")
                       for part in result.get("content", []))
            return (perf_counter() - started) * 1000

    wall = perf_counter()
    rows = sorted(await asyncio.gather(*(call() for _ in range(count))))
    elapsed = perf_counter() - wall
    return {"n": count, "concurrency": concurrency, "p50_ms": round(median(rows), 2),
            "p95_ms": round(rows[math.ceil(.95 * len(rows)) - 1], 2),
            "completed_per_second": round(count / elapsed, 2),
            "starts_in_sample": client.process_starts - starts}


async def benchmark(n, concurrency, arguments):
    from app.services.mcp_client import StdioMcpClient
    one_shot, reused = StdioMcpClient(), StdioMcpClient(reuse=True)
    try:
        cold = await measure(one_shot, n, 1, arguments)
        shared_first = await measure(reused, 1, 1, arguments)
        warm = await measure(reused, n, 1, arguments)
        independent_burst = await measure(one_shot, n, concurrency, arguments)
        shared_burst = await measure(reused, n, concurrency, arguments)
        return {"mode": "local SQLite, real stdio, no model calls", "one_shot_serial": cold,
                "shared_first": shared_first, "shared_warm_serial": warm,
                "one_shot_burst": independent_burst, "shared_burst": shared_burst}
    finally:
        await reused.aclose()
        await one_shot.aclose()


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--calls", type=int, choices=range(2, 31), default=8)
    p.add_argument("--concurrency", type=int, choices=range(1, 5), default=2)
    args = p.parse_args()
    sys.path.insert(0, str(ROOT / "backend"))
    with tempfile.TemporaryDirectory(prefix="devflow-mcp-bench-") as tmp:
        os.environ.update(DATABASE_URL="sqlite:///" + (Path(tmp) / "memory.sqlite").as_posix(),
                          AUTO_SYNC_ENABLED="false", MILVUS_ENABLED="false", LLM_API_KEY="",
                          DASHSCOPE_API_KEY="", DEMO_MODE="true", RAGAS_ENABLED="false",
                          EMBEDDING_PROVIDER="deterministic", EMBEDDING_DIMENSIONS="128",
                          EMBEDDING_MODEL="deterministic-demo", OPENAI_API_KEY="", GITHUB_TOKEN="")
        def local_only(event, parts):
            if event in {"socket.connect", "socket.getaddrinfo"}:
                address = parts[1] if event == "socket.connect" else parts[0]
                host = address[0] if isinstance(address, tuple) else address
                if host not in ("localhost", "127.0.0.1", "::1", None):
                    raise RuntimeError("benchmark network disabled")
        sys.addaudithook(local_only)
        from app.db.session import SessionLocal, engine
        from app.db.models import Base, Repository
        from app.services.conversations import ensure_conversation
        try:
            Base.metadata.create_all(engine)
            with SessionLocal() as db:
                repo = Repository(owner="fixture", name="orders", full_name="fixture/orders")
                db.add(repo)
                db.flush()
                conversation = ensure_conversation(db, repo.id)
                arguments = {"repo_id": str(repo.id), "conversation_id": str(conversation.id), "limit": 1}
                db.commit()
            print(json.dumps(asyncio.run(benchmark(args.calls, args.concurrency, arguments))))
        finally:
            engine.dispose()


if __name__ == "__main__":
    main()
