"""One audit trail through production FastAPI routes, SQLite, real orchestration and human confirmation.
GitHub adapters are fixtures; the unrelated background checkout/index job is suppressed. No paid call, no persistent service, no user database.
Run with the project venv. --out writes a sanitized JSON receipt.
"""
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import AsyncMock, patch
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]
SHA = "a" * 40


def exercise(directory):
    values = dict(DATABASE_URL="sqlite:///" + (Path(directory)/"chain.sqlite").as_posix(),
                  LLM_API_KEY="", OPENAI_API_KEY="", GITHUB_TOKEN="", RAGAS_JUDGE_API_KEY="",
                  DASHSCOPE_API_KEY="", MILVUS_ENABLED="false", AUTO_SYNC_ENABLED="false",
                  EMBEDDING_PROVIDER="deterministic", EMBEDDING_MODEL="deterministic-demo",
                  EMBEDDING_DIMENSIONS="128", DEMO_MODE="true", RAGAS_ENABLED="false",
                  RAG_LLM_ENABLED="false", LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false",
                  LANGSMITH_API_KEY="", LANGCHAIN_API_KEY="")
    os.environ.update(values)
    sys.path.insert(0, str(ROOT/"backend"))
    import httpx
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db.session import engine, SessionLocal
    from app.db.models import Repository, PullRequest
    from app.services import repos_sync
    from app.services.github.client import GitHubClient

    def denied(*a, **kw):
        raise AssertionError("outbound HTTP disabled in offline_chain")
    def pr(num, head, day):
        return dict(id=num, number=num, title=f"Review {num}", body="Rounding boundary review", state="open",
                    head=dict(ref="fix",sha=head), base=dict(ref="main",sha="c"*40),
                    created_at=f"2025-01-{day:02}T12:00:00Z", updated_at=f"2025-01-{day:02}T12:00:00Z")
    github = dict(list_pull_requests=[pr(42,SHA,12),pr(43,"b"*40,13)],
                  list_pull_request_files=[dict(filename="billing/rounding.py",patch="-old\n+new",status="modified",additions=1,deletions=1)],
                  list_pull_request_review_comments=[],
                  list_issues=[dict(id=7,number=7,title="Boundary tests",state="open", labels=[],assignees=[])],
                  list_workflow_runs=[dict(id=901,name="rounding",head_sha=SHA,status="completed",conclusion="failure",
                                           pull_requests=[dict(number=42,head=dict(sha=SHA))])],
                  list_workflow_run_jobs=[dict(name="rounding",conclusion="failure",steps=[])],
                  get_workflow_run_logs="rounding test failed at halfway")
    with ExitStack() as stack:
        from app.core.config import settings
        stack.callback(engine.dispose)
        stack.enter_context(patch.object(settings, "github_token", "fixture-only-not-a-real-token"))
        stack.enter_context(patch("app.api.routes.repos.sync_repository_code_analysis_by_id",new=AsyncMock(return_value=None)))
        for name,data in github.items():
            stack.enter_context(patch.object(repos_sync,name,new=AsyncMock(return_value=data)))
        stack.enter_context(patch.object(httpx.HTTPTransport,"handle_request",denied))
        stack.enter_context(patch.object(httpx.AsyncHTTPTransport,"handle_async_request",denied))
        sent = stack.enter_context(patch.object(GitHubClient,"create_issue_comment",new=AsyncMock(return_value={"id":"OFFLINE-1"})))
        client = stack.enter_context(TestClient(app))
        def req(method, path, **kw):
            r=client.request(method,path,**kw); r.raise_for_status(); return r
        assert req("GET","/health").json()["status"]=="ok"
        with SessionLocal() as db:
            repo=Repository(owner="fixture",name="orders",full_name="fixture/orders")
            db.add(repo); db.commit(); rid=str(repo.id)
        sync=req("POST",f"/api/repos/{rid}/sync",json={"limit":5}).json()
        with SessionLocal() as db:
            pid=str(db.query(PullRequest).filter_by(repo_id=UUID(rid),number=42).one().id)
        question="请审查 PR #42、Issue #7 和 CI，判断能不能合并。"
        plan=req("POST","/api/chat/plan",json={"repo_id":rid,"message":question}).json()
        spec=plan["plan"]
        claim=next(t["claim"] for t in spec["tasks"] if t["task_type"]=="pr_review")
        pin=spec["review_target"]
        assert claim["target_id"]==pid and pin["pr_number"]==42 and pin["head_sha"]==SHA and pin["tested_sha"]==SHA and pin["run_number"]==901
        stream=req("POST","/api/chat/plan/execute/stream",json={"repo_id":rid,"conversation_id":plan["conversation_id"],
                        "message":question,"workflow_spec":spec}).text
        reports=req("GET","/api/chat/workflow-runs",params={"repo_id":rid}).json()
        assert len(reports)==1,stream[-1200:]
        report=reports[0]; wid=report["id"]
        assert wid in stream and report["conversation_id"]==plan["conversation_id"]
        assert report["metrics"]["replan_count"]==1 and report["metrics"]["execution_rounds"]==2,report["metrics"]
        assert any(t["task_type"]=="rag_search" and t["status"]=="success" for t in report["tasks"]),report["tasks"]
        assert any(t["task_type"]=="pr_review" and "42" in t["summary"] for t in report["tasks"])
        meta={"workflow_run_id":wid,"conversation_id":plan["conversation_id"],"pr_number":42,"head_sha":SHA}
        draft=req("POST","/api/action-drafts",json={"repo_id":rid,"target_id":pid,"target_type":"pull_request",
            "draft_type":"pr_comment","metadata":meta,"content":report["final_answer"]}).json()
        assert draft["status"]=="pending_confirmation" and sent.await_count==0
        confirmed=req("POST",f"/api/action-drafts/{draft['id']}/confirm").json()
        assert confirmed["draft"]["status"]=="executed" and confirmed["audit_id"]
        assert sent.await_count==1 and sent.await_args.args[2]==42,sent.await_args
        repeated=client.post(f"/api/action-drafts/{draft['id']}/confirm")
        assert repeated.status_code==400 and sent.await_count==1
        assert draft["review_head_sha"]==SHA and draft["content"]==report["final_answer"] and sent.await_args.args[3]==draft["content"]
        stale_draft=req("POST","/api/action-drafts",json={"repo_id":rid,"target_id":pid,"target_type":"pull_request",
            "draft_type":"pr_comment","metadata":meta,"content":report["final_answer"]}).json()
        github["list_pull_requests"][0]["head"]["sha"]="d"*40
        req("POST",f"/api/repos/{rid}/sync",json={"limit":5})
        old=client.post(f"/api/action-drafts/{stale_draft['id']}/confirm")
        old_state=req("GET",f"/api/action-drafts/{stale_draft['id']}").json()["status"]
        assert old.status_code==409 and old_state=="stale" and sent.await_count==1
        return {"result":"PASS","plan_target":pin,"stale_confirmation_http":old.status_code,"old_draft_state":old_state,
            "old_draft_id":stale_draft["id"],"provider":"offline deterministic; GitHub adapters are fixtures","background_git_checkout":"disabled","external_posts":0,
            "mock_post_calls":sent.await_count,"second_confirmation_http":repeated.status_code,
            "repo_id":rid,"target_pr":42,"target_id":pid,"head":SHA,"synced":sync["synced"],
            "conversation_id":plan["conversation_id"],"workflow_run_id":wid,"draft_id":draft["id"],"draft_metadata":meta,
            "audit_id":confirmed["audit_id"],"state":confirmed["draft"]["status"],
            "report_sha256":hashlib.sha256(report["final_answer"].encode()).hexdigest(),
            "metrics":report["metrics"],"tasks":report["tasks"],"timestamp":datetime.now(timezone.utc).isoformat()}


if __name__=="__main__":
    ap=argparse.ArgumentParser(); ap.add_argument("--out",type=Path); args=ap.parse_args()
    with tempfile.TemporaryDirectory(prefix="devflow-chain-") as tmp:
        result=exercise(tmp)
    print(json.dumps(result,ensure_ascii=True,indent=2))
    if args.out:
        args.out.parent.mkdir(parents=True,exist_ok=True)
        args.out.write_text(json.dumps(result,indent=2,ensure_ascii=False)+"\n",encoding="utf-8",newline="\n")
