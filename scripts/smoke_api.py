"""Bounded local TCP smoke; uses a fresh SQLite DB and closes its own listener."""
import json
import os
import socket
import sys
import tempfile
import threading
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

def main():
    sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"backend"))
    with tempfile.TemporaryDirectory(prefix="devflow-smoke-") as tmp:
        os.environ.update(DATABASE_URL="sqlite:///"+(Path(tmp)/"smoke.sqlite").as_posix(),MILVUS_ENABLED="false",
            AUTO_SYNC_ENABLED="false",LLM_API_KEY="",DASHSCOPE_API_KEY="",OPENAI_API_KEY="",GITHUB_TOKEN="",
            RAGAS_ENABLED="false",EMBEDDING_PROVIDER="deterministic",EMBEDDING_MODEL="deterministic-demo",EMBEDDING_DIMENSIONS="128",
            LANGSMITH_TRACING="false",LANGCHAIN_TRACING_V2="false")
        import uvicorn
        from app.main import app
        from app.db.session import engine
        server=uvicorn.Server(uvicorn.Config(app,host="127.0.0.1",log_level="error"))
        with socket.socket() as sock:
            sock.bind(("127.0.0.1",0))
            base="http://127.0.0.1:"+str(sock.getsockname()[1])
            worker=threading.Thread(target=server.run,kwargs={"sockets":[sock]},daemon=True);worker.start()
            try:
                end=time.monotonic()+20
                while not server.started and worker.is_alive() and time.monotonic()<end:time.sleep(.05)
                assert server.started,"startup did not complete"
                client=build_opener(ProxyHandler({}))
                def read(path):
                    with client.open(base+path,timeout=4) as r:return r.status,json.load(r)
                status,health=read("/health"); assert status==200 and health["status"]=="ok"
                status,repos=read("/api/repos"); assert status==200 and repos==[]
            finally:
                server.should_exit=True; worker.join(timeout=8);engine.dispose()
            assert not worker.is_alive()
    print("loopback /health=200 ok; /api/repos=200 []; listener closed; temporary DB released")
if __name__=="__main__":main()
