"""Bind PR comments to one locally synchronized PR revision. No network precondition is implied."""
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import exists, select, update
from app.db.models import ActionDraft, AgentWorkflowRun, PullRequest


def is_pr_comment(draft):
    kind = draft.draft_type.lower()
    return kind == "pr_comment" or (kind in {"comment", "issue_comment"} and draft.target_type in {"pr", "pull_request"})


def comment_needs_binding(db, draft):
    kind = draft.draft_type.lower()
    if is_pr_comment(draft) or (kind in {"label", "add_label", "add_labels"} and draft.target_type in {"pr", "pull_request"}):
        return True
    if kind not in {"comment", "issue_comment", "label", "add_label", "add_labels", "close_issue"}:
        return False
    # GitHub's issue-comment endpoint also writes to PRs. Renaming an operation must
    # not turn a locally known PR into an unguarded issue target.
    meta = draft.meta or {}
    if "pr_number" in meta:
        return True
    raw = meta.get("target_number") or meta.get("issue_number")
    if raw is not None and str(raw).isdigit():
        return db.scalar(select(PullRequest.id).where(
            PullRequest.repo_id == draft.repo_id, PullRequest.number == int(raw))) is not None
    if draft.target_id is not None:
        return db.scalar(select(PullRequest.id).where(PullRequest.id == draft.target_id)) is not None
    return False


def bind_new_pr_comment(db, draft):
    if not comment_needs_binding(db, draft):
        return
    if draft.target_type not in {"pr", "pull_request"}:
        raise HTTPException(422, "面向 PR 的操作需要 pull_request 类型的目标")
    meta = draft.meta or {}
    nums = [meta[key] for key in ("target_number", "issue_number", "pr_number") if key in meta]
    if any(isinstance(n, bool) or not str(n).isascii() or not str(n).isdigit() or int(n) <= 0 for n in nums):
        raise HTTPException(422, "PR 编号无效")
    if len({int(n) for n in nums}) > 1 or not (draft.target_id or nums):
        raise HTTPException(422, "需要唯一 PR 目标")
    q = select(PullRequest.id, PullRequest.number, PullRequest.head_sha).where(PullRequest.repo_id == draft.repo_id)
    if draft.target_id:
        q = q.where(PullRequest.id == draft.target_id)
    if nums:
        q = q.where(PullRequest.number == int(nums[0]))
    pr = db.execute(q).one_or_none()
    if not pr or not pr.head_sha or ("head_sha" in meta and pr.head_sha != meta["head_sha"]):
        raise HTTPException(409, "PR 不在当前仓库、缺少提交头或草稿所据版本已变")
    if "workflow_run_id" in meta:
        try:
            workflow_id = UUID(str(meta["workflow_run_id"]))
        except ValueError:
            raise HTTPException(422, "workflow_run_id 无效") from None
        workflow = db.get(AgentWorkflowRun, workflow_id)
        pin = ((workflow.spec_json or {}).get("review_target") or {}) if workflow else {}
        if (not workflow or workflow.repo_id != draft.repo_id or pin.get("repo_id") != str(draft.repo_id)
                or pin.get("pr_number") != pr.number or pin.get("head_sha") != pr.head_sha):
            raise HTTPException(409, "工作流报告缺少当前 PR 版本的证据")
    draft.target_id = pr.id
    draft.review_head_sha = pr.head_sha
    draft.meta = {**meta, "pr_number": pr.number, "head_sha": pr.head_sha}


def claim_pending(db, draft):
    # One compare-and-set covers the draft state and the last *locally known* head.
    base = update(ActionDraft).where(ActionDraft.id == draft.id, ActionDraft.status == "pending_confirmation")
    stmt = base
    guarded = comment_needs_binding(db, draft)
    if guarded:
        current = exists(select(PullRequest.id).where(
            PullRequest.repo_id == ActionDraft.repo_id, PullRequest.id == ActionDraft.target_id,
            PullRequest.head_sha == ActionDraft.review_head_sha))
        stmt = stmt.where(ActionDraft.review_head_sha.is_not(None), current)
    claimed = db.execute(stmt.values(status="executing").execution_options(synchronize_session=False)).rowcount
    if claimed:
        # Publish the claim before the first external call. Interrupted sends require reconciliation, not retries.
        db.commit()
        return True
    if guarded:
        stale = db.execute(base.values(status="stale", error_message="PR 头已变或缺少原始绑定，请重新评审")
                           .execution_options(synchronize_session=False)).rowcount
        if stale:
            return False
    db.rollback()
    raise HTTPException(409, "草稿已被其他审批或取消请求领取")
