"""Manual only: explicitly separate real cloud retrieval from start_api.ps1 (offline illustration)."""
import argparse
import os
from pathlib import Path
import sys
from urllib.parse import urlparse

ROOT=Path(__file__).resolve().parents[1]
def main():
    p=argparse.ArgumentParser(); cmd=p.add_mutually_exclusive_group();cmd.add_argument("--probe-embedding",action="store_true");cmd.add_argument("--serve",action="store_true");p.add_argument("--port",type=int,default=8001)
    args=p.parse_args()
    os.chdir(ROOT/"backend");sys.path.insert(0,str(ROOT/"backend"))
    from app.core.config import settings as s
    endpoint=urlparse(s.dashscope_embedding_base_url)
    vector_host=endpoint.hostname or ""
    official_vector=(endpoint.scheme=="https" and (vector_host=="dashscope.aliyuncs.com" or
                     vector_host.endswith(".cn-beijing.maas.aliyuncs.com")) and "your_workspace" not in vector_host)
    checks={"official_endpoints":s.llm_base_url.rstrip("/")=="https://api.deepseek.com" and official_vector,
            "chat":s.llm_model=="deepseek-v4-pro" and bool(s.llm_api_key),"embedding":s.embedding_provider=="dashscope" and
            s.embedding_model=="text-embedding-v4" and s.embedding_dimensions==1024 and bool(s.dashscope_api_key),
            "store":s.milvus_enabled and s.milvus_collection=="devflow_bailian_v4_1024_v1",
            "auto_sync_disabled":not s.auto_sync_enabled}
    print("configuration (keys redacted):",checks)
    if not all(checks.values()):raise SystemExit("Use docs/cloud-example.env with a separate database/collection. No network request made.")
    if args.probe_embedding:
        from app.services.rag.embeddings import embed_text
        vec=embed_text("公开演示：退款舍入规则"); print("provider=dashscope dimensions=",len(vec))
    elif args.serve:
        import uvicorn
        uvicorn.run("app.main:app",host="127.0.0.1",port=args.port)
    else: print("preflight only; no API call")
if __name__=="__main__":main()
