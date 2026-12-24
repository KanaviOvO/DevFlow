"""Run the repository pytest suite with in-memory SQL and no external network."""
import os
import socket
import sys
from pathlib import Path

def main():
    root = Path(__file__).resolve().parents[1]
    os.chdir(root / "backend")
    sys.path.insert(0, str(root / "backend"))
    os.environ.update({k:"" for k in ("LLM_API_KEY","OPENAI_API_KEY","EMBEDDING_API_KEY","DASHSCOPE_API_KEY",
                      "RERANK_API_KEY","RAGAS_JUDGE_API_KEY","GITHUB_TOKEN","LANGSMITH_API_KEY","LANGCHAIN_API_KEY")})
    # Enable the features under test; tests supply fake stores/models/scorers, not credentials.
    os.environ.update(DATABASE_URL="sqlite+pysqlite:///:memory:",AUTO_SYNC_ENABLED="false",
                      MILVUS_ENABLED="true",MILVUS_URI="http://127.0.0.1:1",RAG_LLM_ENABLED="true",RAGAS_ENABLED="true",
                      LANGSMITH_TRACING="false",LANGCHAIN_TRACING_V2="false",HF_HUB_OFFLINE="1",
                      EMBEDDING_PROVIDER="deterministic",EMBEDDING_MODEL="deterministic-demo",EMBEDDING_DIMENSIONS="128")
    def offline(event,args):
        if event in {"socket.connect","socket.getaddrinfo"}:
            dest = args[1] if event=="socket.connect" else args[0]
            if event=="socket.connect" and isinstance(dest,str): return # local named socket
            host = dest[0] if isinstance(dest,tuple) else dest
            if host not in {"localhost","127.0.0.1","::1",None}: raise RuntimeError("pytest blocked external network")
    sys.addaudithook(offline)
    import pytest
    return pytest.main(["-q",*sys.argv[1:]])
if __name__=="__main__":raise SystemExit(main())
