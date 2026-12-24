"""Business views of an Actions run must agree without rewriting raw conclusions."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.routes import chat, pull_requests, reports, workspaces
from app.db.models import Base, PullRequest, Repository, WorkflowRun
from app.schemas.reports import WeeklyReportRequest
from app.services.agents.planner_agent import PlannerAgent
from app.services.review_targets import resolve_review_targets
from app.schemas.workflow import WorkflowSpec


@pytest.fixture
def ci_repo():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        repo = Repository(owner="fixture", name="orders", full_name="fixture/orders")
        db.add(repo)
        db.flush()
        pr = PullRequest(repo_id=repo.id, number=42, title="Refund review", head_sha="bound")
        db.add(pr)
        now = datetime.now(timezone.utc)
        fixture = [
            (901, "started-but-failed", "completed", "startup_failure"),
            (902, "cancelled-check", "completed", "cancelled"),
            (903, "timeout-check", "completed", "timed_out"),
            (904, "neutral-check", "completed", "neutral"),
            (905, "not-finished", "in_progress", "failure"),
        ]
        runs = [
            WorkflowRun(repo_id=repo.id, github_run_id=num, name=name, status=status, conclusion=conclusion,
                        created_at=now - timedelta(minutes=910-num), head_sha=pr.head_sha,
                        pr_heads=[{"number":pr.number, "head_sha":pr.head_sha}], logs_text=name)
            for num, name, status, conclusion in fixture
        ]
        db.add_all(runs)
        db.commit()
        yield db, repo, pr, runs
    engine.dispose()


@pytest.mark.asyncio
async def test_direct_pr_chat_dag_and_latest_failed_run_agree(ci_repo, monkeypatch):
    db, repo, pr, runs = ci_repo
    monkeypatch.setattr(pull_requests, "search_repository_code", lambda *args, **kw: [])
    monkeypatch.setattr(pull_requests, "search_similar_documents", lambda *args, **kw: [])
    _, direct, counts = pull_requests._build_pr_analysis_context(db, pr)
    targets = resolve_review_targets(repo.id, [pr], runs, "PR #42")
    chat_ci = chat._ci_summary(targets, repo.id)
    assert direct["ci_summary"]["failed_runs"] == counts["failed_ci"] == chat_ci["failed_runs"] == 3
    assert {r["conclusion"] for r in direct["ci_summary"]["failed"]} == {"startup_failure", "cancelled", "timed_out"}
    assert all(r["status"] == "completed" for r in direct["ci_summary"]["failed"])
    assert resolve_review_targets(repo.id, [pr], runs, "最近失败的 CI").run.github_run_id == 903

    context, runners = chat._build_engineering_workflow_runtime(repo, db, "审查 PR #42 与 CI", {})
    plan = WorkflowSpec.model_validate(await PlannerAgent().run({"message":"审查 PR #42 与 CI"}, context))
    baseline = next(task for task in plan.tasks if task.task_type == "repo_health")
    result = await runners["repo_health"](baseline, plan, context)
    assert result.output["failed_ci"] == 3 and "3 次失败 CI 运行" in result.output["answer"]


@pytest.mark.asyncio
async def test_draft_weeklies_and_repo_health_count_the_same_adverse_runs(ci_repo, monkeypatch):
    db, repo, _, runs = ci_repo
    monkeypatch.setattr(reports, "add_document", lambda *args, **kw: None)
    monkeypatch.setattr(chat, "add_document", lambda *args, **kw: None)
    monkeypatch.setattr(workspaces, "add_document", lambda *args, **kw: None)
    today = datetime.now(timezone.utc).date()
    week = WeeklyReportRequest(repo_id=repo.id, start_date=today-timedelta(days=1), end_date=today)
    preview, _ = chat._draft_for_action("send_report", "发送报告", repo, [], [], runs)
    assert "失败 CI 运行：3" in preview
    assert (await reports.repo_health(week, db))["metrics"]["failed_ci_runs"] == 3
    weekly = (await reports.weekly_report(week, db))["report_markdown"]
    chat_weekly = await chat._build_conversation_tools(repo, None, db)["report_agent.generate_weekly_report"]({}, {})
    for text in (weekly, chat_weekly["answer"]):
        assert "失败 CI：3 次" in text
        assert "timeout-check: timed_out" in text and "cancelled-check: cancelled" in text
        assert "neutral-check:" not in text and "not-finished:" not in text
    multi = workspaces.MultiRepoReportRequest(repo_ids=[repo.id], start_date=week.start_date, end_date=week.end_date)
    workspace = await workspaces.multi_repo_report(multi, db, None)
    assert workspace["metrics"]["failed_ci"] == 3 and "失败 CI：3" in workspace["report_markdown"]


def test_adverse_log_enters_index_and_chat_evidence_but_pending_log_does_not(ci_repo, monkeypatch):
    from app.services.chat_memory import EvidenceStore
    from app.services.rag import indexing
    db, repo, _, _ = ci_repo
    documents, evidence = [], []
    def capture_index(db, repo_id, source_types, payloads, **kw):
        documents.extend(item for item in payloads if item.source_type == "workflow_run")
        return []
    monkeypatch.setattr(indexing, "replace_documents", capture_index)
    indexing.index_repository_documents(db, repo.id, generate_embeddings=False, sync_vector_store=False)
    store = EvidenceStore(db)
    original = store._add
    def capture_evidence(*args, **kwargs):
        if args[2] == "workflow_run":
            evidence.append(args[-1]["conclusion"])
        return original(*args, **kwargs)
    monkeypatch.setattr(store, "_add", capture_evidence)
    store.rebuild_repo(repo)
    assert set(evidence) == set(item.metadata["conclusion"] for item in documents) == {"startup_failure","cancelled","timed_out"}
