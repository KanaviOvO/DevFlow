import asyncio
from unittest.mock import AsyncMock
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from app.api.routes import action_drafts, chat
from app.db.models import ActionDraft, AuditLog, Issue, PullRequest, Repository, User
from app.db.session import Base
from app.schemas.action_drafts import ActionDraftCreateRequest


@pytest.fixture
def env(tmp_path):
    engine = create_engine("sqlite:///" + str(tmp_path / "draft.db"))
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        user = User(name="Ada", role="owner")
        repo = Repository(owner="acme", name="orders", full_name="acme/orders")
        other = Repository(owner="acme", name="docs", full_name="acme/docs")
        db.add_all([user, repo, other]); db.flush()
        pr = PullRequest(repo_id=repo.id, number=42, title="rounding", head_sha="v2")
        latest = PullRequest(repo_id=repo.id, number=43, title="another", head_sha="v3")
        issue = Issue(repo_id=repo.id, number=5, title="unrelated bug")
        db.add_all([pr, latest, issue]); db.commit()
        yield db, user, repo, other, pr, issue
    engine.dispose()


def payload(repo, pr, **meta):
    return ActionDraftCreateRequest(repo_id=repo.id, target_id=pr.id, target_type="pull_request",
                                    draft_type="pr_comment", content="evidence", metadata=meta)


@pytest.mark.asyncio
async def test_stale_and_legacy_drafts_never_reach_external_call(env, monkeypatch):
    db, user, repo, other, pr, issue = env
    send = AsyncMock()
    monkeypatch.setattr(action_drafts, "_execute_github_draft", send)
    first = await action_drafts.create_action_draft(payload(repo, pr), db, user)
    assert first.review_head_sha == "v2" and first.meta["pr_number"] == 42
    legacy = ActionDraft(repo_id=repo.id, target_id=pr.id, draft_type="pr_comment",
                         target_type="pr", title="", content="", meta={"head_sha": "v3"})
    pr.head_sha = "v3"; db.add(legacy); db.commit()
    for draft in (first, legacy):
        with pytest.raises(HTTPException) as err:
            await action_drafts.confirm_action_draft(draft.id, db, user)
        assert err.value.status_code == 409 and draft.status == "stale"
    assert send.await_count == 0 and len(db.scalars(select(AuditLog).where(AuditLog.action == "action_draft.stale")).all()) == 2


@pytest.mark.asyncio
async def test_create_checks_repo_number_and_requested_or_missing_head(env):
    db, user, repo, other, pr, issue = env
    for req in [payload(other, pr), payload(repo, pr, pr_number=43), payload(repo, pr, head_sha="v1"),
                payload(repo, pr, workflow_run_id="bad"),
                ActionDraftCreateRequest(repo_id=repo.id, draft_type="issue_comment", content="old",
                                         metadata={"issue_number": 42})]:
        with pytest.raises(HTTPException):
            await action_drafts.create_action_draft(req, db, user)
    pr.head_sha = None; db.commit()
    with pytest.raises(HTTPException):
        await action_drafts.create_action_draft(payload(repo, pr), db, user)


@pytest.mark.asyncio
async def test_second_session_cannot_send_while_first_is_in_flight(env, monkeypatch):
    db, user, repo, other, pr, issue = env
    draft = await action_drafts.create_action_draft(payload(repo, pr), db, user)
    submitted, finish = asyncio.Event(), asyncio.Event()
    calls = []
    async def send(db, draft, repo):
        calls.append(action_drafts._target_number(db, draft)); submitted.set()
        await finish.wait()
        return {"id": 17}
    monkeypatch.setattr(action_drafts, "_execute_github_draft", send)
    with Session(db.get_bind(), expire_on_commit=False) as other_session:
        # Deliberately keep a stale, pending ORM instance; a plain Python status check would pass.
        previously_pending = other_session.get(ActionDraft, draft.id)
        other_user = other_session.get(User, user.id)
        other_session.commit()
        t = asyncio.create_task(action_drafts.confirm_action_draft(draft.id, db, user))
        await asyncio.wait_for(submitted.wait(), 5)
        try:
            assert previously_pending.status == "pending_confirmation"
            with pytest.raises(HTTPException) as duplicate:
                await action_drafts.confirm_action_draft(draft.id, other_session, other_user)
            assert duplicate.value.status_code == 409
        finally:
            finish.set()
        assert (await t)["draft"].status == "executed" and calls == [42]


@pytest.mark.asyncio
async def test_non_pr_issue_draft_still_valid(env, monkeypatch):
    db, user, repo, other, pr, issue = env
    req = ActionDraftCreateRequest(repo_id=repo.id, target_id=issue.id, content="investigate")
    draft = await action_drafts.create_action_draft(req, db, user)
    send = AsyncMock(return_value={"id": 1})
    monkeypatch.setattr(action_drafts, "_execute_github_draft", send)
    assert draft.review_head_sha is None and action_drafts._target_number(db, draft) == 5
    assert (await action_drafts.confirm_action_draft(draft.id, db, user))["draft"].status == "executed"
    send.assert_awaited_once()


@pytest.mark.asyncio
async def test_chat_comment_scopes_content_and_id_before_safety_agent(env, monkeypatch):
    db, user, repo, other, pr, issue = env
    async def fake(self, data, ctx):
        return {"draft": data["draft"], "risk_level": "medium"}
    monkeypatch.setattr(chat.SafetyAgent, "run", fake)
    tool = chat._build_conversation_tools(repo, None, db)["safety_agent.classify_action_risk"]
    bad = await tool({"message": "给这个 PR 写评论"}, {})
    assert bad["evidence_gap"] and db.query(ActionDraft).count() == 0
    result = await tool({"message": "给 PR #42 写评论"}, {})
    draft = db.scalars(select(ActionDraft)).one()
    assert draft.target_id == pr.id and draft.review_head_sha == "v2"
    assert "#42" in draft.content and "#43" not in draft.content and result["citations"][-1]["id"] == str(pr.id)


@pytest.mark.asyncio
@pytest.mark.parametrize("message", ["关闭 PR #42", "帮我把结论写回 PR #42"])
async def test_unsupported_intent_never_creates_a_draft(env, message):
    from app.schemas.workflow import WorkflowSpec
    from app.services.agents.planner_agent import PlannerAgent
    db, user, repo, _, pr, _ = env
    tool = chat._build_conversation_tools(repo, None, db)["safety_agent.classify_action_risk"]
    assert (await tool({"message": message}, {}))["evidence_gap"]
    context, runners = chat._build_engineering_workflow_runtime(repo, db, message, {})
    spec = WorkflowSpec.model_validate(await PlannerAgent().run({"message": message}, context))
    task = next(t for t in spec.tasks if t.task_type == "safety_review")
    assert (await runners["safety_review"](task, spec, context)).status == "skipped"
    request = ActionDraftCreateRequest(repo_id=repo.id, target_id=pr.id, target_type="pull_request",
                                       draft_type="close_pr", content="not a comment")
    with pytest.raises(HTTPException) as err:
        await action_drafts.create_action_draft(request, db, user)
    assert err.value.status_code == 422 and db.query(ActionDraft).count() == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("code,request_id,expected", [
    (422, "test-id", "failed"), (422, None, "needs_reconciliation"),
    (408, "test-id", "needs_reconciliation"), (429, "test-id", "needs_reconciliation"),
    (500, "test-id", "needs_reconciliation"), (502, "test-id", "needs_reconciliation"),
    (503, "test-id", "needs_reconciliation"), (504, "test-id", "needs_reconciliation"),
])
async def test_delivery_receipt_classification(env, monkeypatch, code, request_id, expected):
    import httpx
    db, user, repo, _, pr, _ = env
    monkeypatch.setattr(action_drafts.settings, "github_token", "fixture-token")
    repo.api_base_url = "https://api.github.com"
    req = httpx.Request("POST", "https://api.github.com/repos/fixture/orders")
    response = httpx.Response(code, request=req, headers={"x-github-request-id": request_id} if request_id else {},
                              text="arbitrary response body must not be persisted")
    send = AsyncMock(side_effect=httpx.HTTPStatusError("any wording", request=req, response=response))
    monkeypatch.setattr(action_drafts.GitHubClient, "create_issue_comment", send)
    draft = await action_drafts.create_action_draft(payload(repo, pr), db, user)
    confirm = await action_drafts.confirm_action_draft(draft.id, db, user)
    assert confirm["draft"].status == expected
    assert draft.execution_result["http_status"] == code
    assert draft.execution_result["request_id"] == request_id
    assert "arbitrary" not in str(draft.execution_result)
    assert db.get(AuditLog, confirm["audit_id"]).status == expected
    send.assert_awaited_once()


@pytest.mark.asyncio
async def test_write_then_timeout_is_not_replayed(env, monkeypatch):
    import httpx
    db, user, repo, _, pr, _ = env
    monkeypatch.setattr(action_drafts.settings, "github_token", "fixture-token")
    writes = []
    async def send(*args):
        writes.append(args[-2])
        raise httpx.ReadTimeout("simulated lost receipt")
    monkeypatch.setattr(action_drafts.GitHubClient, "create_issue_comment", send)
    draft = await action_drafts.create_action_draft(payload(repo, pr), db, user)
    confirm = await action_drafts.confirm_action_draft(draft.id, db, user)
    assert confirm["draft"].status == "needs_reconciliation" and writes == [42]
    assert db.get(AuditLog, confirm["audit_id"]).status == "needs_reconciliation"
    with pytest.raises(HTTPException) as duplicate:
        await action_drafts.confirm_action_draft(draft.id, db, user)
    assert duplicate.value.status_code == 400 and writes == [42]


@pytest.mark.asyncio
async def test_missing_token_and_legacy_unsupported_action_are_precheck(env, monkeypatch):
    db, user, repo, _, pr, _ = env
    monkeypatch.setattr(action_drafts.settings, "github_token", None)
    send = AsyncMock()
    monkeypatch.setattr(action_drafts.GitHubClient, "create_issue_comment", send)
    draft = await action_drafts.create_action_draft(payload(repo, pr), db, user)
    legacy = ActionDraft(repo_id=repo.id, draft_type="close_pr", target_type="repository", title="", content="")
    db.add(legacy); db.commit()
    for row, error in [(draft, "missing_github_token"), (legacy, "invalid_action_or_target")]:
        result = await action_drafts.confirm_action_draft(row.id, db, user)
        assert result["draft"].status == "failed_precheck" and row.execution_result["error_kind"] == error
    send.assert_not_awaited()


@pytest.mark.asyncio
async def test_creation_audit_uses_bound_target_and_keeps_raw_request(env):
    db, user, repo, _, pr, _ = env
    request = ActionDraftCreateRequest(
        repo_id=repo.id, target_type="pr", draft_type="comment",
        content="fixture", metadata={"pr_number": 42},
    )
    draft = await action_drafts.create_action_draft(request, db, user)
    audit = db.scalars(select(AuditLog).where(AuditLog.action == "action_draft.create")).one()
    assert draft.target_id == pr.id and draft.target_type == "pull_request"
    assert audit.target_id == str(pr.id) and audit.target_type == draft.target_type
    assert audit.request_json["target_type"] == "pr"
    assert audit.request_json["target_id"] is None
    assert audit.request_json["metadata"] == {"pr_number": 42}
