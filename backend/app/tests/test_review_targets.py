"""P1: target resolution, pinned plan execution, sync provenance and legacy SQLite."""
from types import SimpleNamespace as Row
from datetime import datetime, timezone
import pytest
from sqlalchemy import create_engine, text, select, inspect
from sqlalchemy.orm import Session
from app.services.review_targets import resolve_review_targets, WorkflowTargetResolutionError
from app.db.review_schema import upgrade_review_identity
from app.db.models import Repository, PullRequest, WorkflowRun
from app.db.session import Base
from app.api.routes.chat import _build_conversation_tools, _build_engineering_workflow_runtime
from app.services.agents.pr_review_agent import PRReviewAgent


def fixture():
    pr = Row(repo_id="orders", number=42, head_sha="head2", merge_sha="merge2")
    latest = Row(repo_id="orders", number=43, head_sha="head3", merge_sha="merge3")
    def run(n, tested, pn, head, repo="orders", conclusion="failure"):
        return Row(repo_id=repo, github_run_id=n, head_sha=tested,
                   pr_heads=[dict(number=pn, head_sha=head)], conclusion=conclusion)
    return pr, latest, [
        run(101, "head1", 42, "head1"),           # same PR, obsolete head
        run(102, "merge2", 42, "head2", conclusion="success"),
        run(103, "other-merge", 42, "head2"),    # unverified merge
        run(104, "head3", 43, "head3"),          # related to a different PR
        run(105, "head2", 42, "head2", "other")]


def test_resolve_preserves_head_and_relation():
    a,b,runs=fixture()
    t=resolve_review_targets("orders", [a,b], runs, "check PR #42")
    assert t.pr is a and t.run.github_run_id == 102 and t.binding("orders")["tested_sha"] == "merge2"
    for n in (101, 103, 104):
        assert resolve_review_targets("orders",[a,b],runs,"PR #42",run_number=n).run is None
    with pytest.raises(WorkflowTargetResolutionError):
        resolve_review_targets("orders",[a,b],runs,"PR #42",run_number=105)
    with pytest.raises(WorkflowTargetResolutionError):
        resolve_review_targets("orders",[a,b],runs,"PR #42",pr_number=43)
    with pytest.raises(WorkflowTargetResolutionError):
        resolve_review_targets("orders",[a,b],runs,"PR #404")
    assert resolve_review_targets("orders",[a,b],runs,"最新 PR").pr is b
    assert resolve_review_targets("orders",[a,b],runs,"请评估此 PR").pr is None
    assert resolve_review_targets("orders",[a,b],runs,"PR #42",run_number=101).gap == "ci_unverified"
    assert resolve_review_targets("orders",[a,b],[],"PR #42").gap == "ci_missing"


def test_nullable_migration_is_repeatable():
    eng=create_engine("sqlite://")
    with eng.begin() as c:
        c.exec_driver_sql("CREATE TABLE pull_requests (id INTEGER PRIMARY KEY)")
        c.exec_driver_sql("CREATE TABLE workflow_runs (id INTEGER PRIMARY KEY)")
        c.exec_driver_sql("INSERT INTO workflow_runs VALUES (7)")
    upgrade_review_identity(eng); upgrade_review_identity(eng)
    with eng.connect() as c:
        assert c.execute(text("SELECT head_sha,pr_heads,run_attempt FROM workflow_runs WHERE id=7")).one() == (None,None,None)


@pytest.mark.asyncio
async def test_real_chat_and_dag_share_verified_evidence(monkeypatch):
    from app.services.agents.planner_agent import PlannerAgent
    from app.schemas.workflow import WorkflowSpec
    captured = []
    async def specialist(self, data, ctx):
        captured.append((data["number"], ctx["ci_summary"]))
        return dict(summary="demo", risk_points=[], test_suggestions=[], merge_recommendation="review",confidence=0.8)
    monkeypatch.setattr(PRReviewAgent, "run", specialist)
    eng=create_engine("sqlite://")
    Base.metadata.create_all(eng)
    with Session(eng) as db:
        repo=Repository(owner="a", name="b", full_name="a/b");db.add(repo);db.flush()
        a=PullRequest(repo_id=repo.id,number=42,title="42",head_sha="v2",merge_sha="m2")
        b=PullRequest(repo_id=repo.id,number=43,title="43",head_sha="v3")
        ci=WorkflowRun(repo_id=repo.id,github_run_id=77,head_sha="v2",pr_heads=[{"number":42,"head_sha":"v2"}],run_attempt=1,name="unit",status="completed",conclusion="success")
        bad=WorkflowRun(repo_id=repo.id,github_run_id=78,head_sha="v1",pr_heads=[{"number":42,"head_sha":"v1"}],name="obsolete",status="completed",conclusion="failure")
        db.add_all([a,b,ci,bad]);db.commit()
        tool=_build_conversation_tools(repo,None,db)["pr_review_agent.analyze_pr"]
        msg="Review PR #42 before merge; check CI"
        result=await tool({"message":msg},{})
        assert result["citations"][0]["id"]==str(a.id) and captured[-1][1]["failed_runs"]==0
        assert result["citations"][0]["run_number"]==77 and result["citations"][0]["head_sha"]=="v2"
        print("modified requested=42 actual=pr-42 run=77 head=v2 match=True")
        bad_result=await tool({"message":"PR #404"},{})
        assert not bad_result["citations"] and "404" in bad_result["evidence_gap"]
        ctx,runners=_build_engineering_workflow_runtime(repo,db,msg,{})
        spec=WorkflowSpec.model_validate(await PlannerAgent().run({"message":msg},ctx))
        pr_task=next(t for t in spec.tasks if t.task_type=="pr_review")
        ok=await runners[pr_task.task_type](pr_task,spec,ctx)
        assert ok.status=="success" and ok.citations[0]["run_number"]==77
        a.head_sha="v3b"; db.commit()
        ctx2,runners2=_build_engineering_workflow_runtime(repo,db,msg,{})
        stale=await runners2[pr_task.task_type](pr_task,spec,ctx2)
        assert stale.status=="skipped" and "snapshot_changed" in stale.summary

@pytest.mark.asyncio
async def test_sync_persists_link_snapshot_and_clears_previous_attempt(monkeypatch):
    from app.services import repos_sync
    from app.schemas.repos import RepoSyncRequest
    def returns(payload):
        async def mock(*args, **kwargs):
            return payload
        return mock
    monkeypatch.setattr(repos_sync, "list_pull_requests", returns([{
        "id":82,"number":42,"head":{"sha":"abc","ref":"refund"},"merge_commit_sha":"merge-ab"}]))
    patch = {"id":9001,"name":"unit","head_sha":"merge-ab","run_attempt":2,"status":"completed","conclusion":"success",
             "pull_requests":[{"number":42,"head":{"sha":"abc"}}]}
    monkeypatch.setattr(repos_sync, "list_workflow_runs", returns([patch]))
    for name in ("list_workflow_run_jobs","list_pull_request_files","list_pull_request_review_comments"):
        monkeypatch.setattr(repos_sync,name,returns([]))
    eng = create_engine("sqlite://")
    Base.metadata.create_all(eng)
    with Session(eng) as db:
        repo=Repository(owner="a",name="b",full_name="a/b",provider="github");db.add(repo);db.flush()
        db.add(WorkflowRun(repo_id=repo.id,github_run_id=9001,name="unit",status="completed",conclusion="failure",logs_text="old run failed",run_attempt=1))
        db.commit()
        await repos_sync.sync_repository(db,repo,RepoSyncRequest(sync_issues=False))
        pr=db.scalar(select(PullRequest))
        run=db.scalar(select(WorkflowRun))
        assert pr.head_sha=="abc" and run.pr_heads==[{"number":42,"head_sha":"abc"}]
        assert run.run_attempt==2 and run.logs_text is None
        actual=resolve_review_targets(repo.id,[pr],[run],"PR #42")
        assert actual.run is run and actual.binding(repo.id)["tested_sha"] == "merge-ab"


@pytest.mark.parametrize("status,conclusion,outcome,gap", [
    ("queued", None, "pending", "ci_incomplete"),
    ("waiting", None, "pending", "ci_incomplete"),
    ("in_progress", "failure", "pending", "ci_incomplete"),
    ("completed", "neutral", "completed_acceptable", None),
    ("completed", "skipped", "completed_acceptable", None),
    ("completed", "timed_out", "completed_adverse", None),
    ("completed", "cancelled", "completed_adverse", None),
    ("completed", "action_required", "completed_adverse", None),
    ("completed", None, "unknown", "ci_outcome_unknown"),
])
def test_ci_run_status_is_not_required_checks_status(status, conclusion, outcome, gap):
    pr, _, runs = fixture()
    selected = runs[1]
    selected.status, selected.conclusion = status, conclusion
    target = resolve_review_targets("orders", [pr], [selected], "PR #42")
    assert target.gap == gap
    assert target.binding("orders")["ci_status"] == status
    assert target.binding("orders")["ci_conclusion"] == conclusion
    assert target.binding("orders")["ci_outcome"] == outcome


def test_structured_plan_pin_preserves_old_target_and_checks_text_conflicts():
    from app.api.routes.chat import _build_engineering_workflow_runtime
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        repo = Repository(owner="fixture", name="orders", full_name="fixture/orders")
        db.add(repo); db.flush()
        db.add_all([PullRequest(repo_id=repo.id, number=42, title="original", head_sha="a"),
                    PullRequest(repo_id=repo.id, number=43, title="newer", head_sha="b"),
                    WorkflowRun(repo_id=repo.id, github_run_id=901, name="CI", head_sha="a",
                                status="completed", conclusion="success", pr_heads=[{"number":42,"head_sha":"a"}])])
        db.commit()
        context, _ = _build_engineering_workflow_runtime(repo, db, "最新 PR 评审", {},
                                                         pinned_pr_number=42, pinned_run_number=901)
        assert context["review_target"]["pr_number"] == 42 and context["review_target"]["run_number"] == 901
        with pytest.raises(WorkflowTargetResolutionError, match="target_argument_conflict"):
            _build_engineering_workflow_runtime(repo, db, "PR #43", {}, pinned_pr_number=42)
