"""API-only demo process; apply offline overrides before importing any app module."""
import os
import runpy
import sys
from pathlib import Path


def main():
    if os.environ.get("DEVFLOW_DEMO_OFFLINE") == "1":
        os.environ["LLM_API_KEY"] = ""
        os.environ["RAGAS_JUDGE_API_KEY"] = ""
        for name in ("GITHUB_TOKEN", "FEISHU_FEEDBACK_WEBHOOK_URL", "OPENAI_API_KEY"):
            os.environ[name] = ""
        os.environ["LANGSMITH_TRACING"] = "false"
        os.environ["LANGCHAIN_TRACING_V2"] = "false"
    if sys.argv[1:] == ["seed"]:
        runpy.run_path(str(Path(__file__).with_name("seed_demo_data.py")), run_name="__main__")
    elif len(sys.argv) == 3 and sys.argv[1] == "serve":
        import uvicorn

        uvicorn.run("app.main:app", host="127.0.0.1", port=int(sys.argv[2]))
    else:
        raise SystemExit("expected: serve PORT | seed")


if __name__ == "__main__":
    main()
