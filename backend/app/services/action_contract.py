"""Shared action/target contract for previews, new drafts and legacy execution."""
from dataclasses import dataclass
import re

from sqlalchemy import select

from app.db.models import Issue
from app.services.pr_draft_binding import bind_new_pr_comment
from app.services.review_targets import WorkflowTargetResolutionError, resolve_review_targets


class ActionContractError(WorkflowTargetResolutionError):
    pass


@dataclass(frozen=True)
class ActionRule:
    targets: frozenset[str]
    external: bool = True


ACTIONS = {
    "pr_comment": ActionRule(frozenset({"pull_request"})),
    "issue_comment": ActionRule(frozenset({"issue"})),
    "create_issue": ActionRule(frozenset({"repository"})),
    "send_report": ActionRule(frozenset({"repository"}), external=False),
    "close_issue": ActionRule(frozenset({"issue"})),
    "label": ActionRule(frozenset({"issue", "pull_request"})),
}


def classify_write_intent(message: str) -> str | None:
    text = message.lower()
    pr = bool(re.search(r"\bpr\b|pull[\s_-]*request|合并请求", text))
    if "关闭" in text or re.search(r"\bclose\b", text):
        if pr:
            return "close_pr"  # intentionally not supported
        if "issue" in text or "工单" in text or "议题" in text:
            return "close_issue"
    if any(t in text for t in ("评论", "回复")) or re.search(r"\b(?:comment|reply|post)\b", text):
        return "comment"
    if any(t in text for t in ("create issue", "new issue")) or re.search(r"(?:创建|新建|开)(?:一个)?\s*(?:issue|工单|议题)", text):
        return "create_issue"
    if "send_report" in text or re.search(r"\bsend\b.*\breport\b|发送.*报告|发.*报告", text):
        return "send_report"
    if re.search(r"\blabel\b|打标签|改标签|添加标签", text):
        return "label"
    if re.search(r"\bwrite[ -]?back\b|写回|回写", text):
        return "write_back"  # insufficient action intent, never a comment alias
    return None


def normalize_action(kind: str, target_type: str) -> tuple[str, str, ActionRule]:
    target = {"pr": "pull_request"}.get(target_type.lower(), target_type.lower())
    action = {"add_label": "label", "add_labels": "label"}.get(kind.lower(), kind.lower())
    if action == "comment":
        action = {"pull_request": "pr_comment", "issue": "issue_comment"}.get(target, "comment")
    rule = ACTIONS.get(action)
    if not rule:
        raise ActionContractError(f"不支持或未明确指定写操作：{action}；未创建可执行草稿。")
    if target not in rule.targets:
        raise ActionContractError(f"动作 {action} 与目标类型 {target} 不匹配。")
    return action, target, rule


def metadata_number(meta, *keys) -> int | None:
    values = [meta[k] for k in keys if k in meta]
    if any(isinstance(v, bool) or not str(v).isascii() or not str(v).isdigit() or int(v) <= 0 for v in values):
        raise ActionContractError("目标编号无效。")
    numbers = {int(v) for v in values}
    if len(numbers) > 1:
        raise ActionContractError("目标编号互相冲突。")
    return next(iter(numbers), None)


def labels_for(meta):
    labels = meta.get("labels")
    if not isinstance(labels, list) or not labels or any(not isinstance(v, str) or not v.strip() for v in labels):
        raise ActionContractError("标签动作需要明确的 labels；不会从草稿标题推断。")
    return [v.strip() for v in labels]


def resolve_action_scope(action, message, repo, issues, prs, runs, issue_no, meta):
    if action in {"create_issue", "send_report"}:
        normalize_action(action, "repository")
        return action, "repository", None, [], []
    if action not in {"comment", "close_issue", "label"}:
        normalize_action(action or "unspecified", "repository")  # raises for unsupported intent
    targets = resolve_review_targets(repo.id, prs, runs, message)
    if bool(targets.pr) == bool(issue_no):
        raise ActionContractError("请明确指定当前仓库里的一个 Issue 或 PR。")
    if targets.pr:
        target_type, row = "pull_request", targets.pr
        if not row.head_sha:
            raise ActionContractError("PR 缺少已同步的提交标识。")
    else:
        target_type = "issue"
        candidates = [item for item in issues if item.repo_id == repo.id and item.number == issue_no]
        if len(candidates) != 1:
            raise ActionContractError(f"当前仓库中未找到唯一 Issue #{issue_no}。")
        row = candidates[0]
    canonical, _, _ = normalize_action(action, target_type)
    if canonical == "label":
        labels_for(meta)
    return canonical, target_type, row, [row] if target_type == "issue" else [], [row] if target_type == "pull_request" else []


def _issue_target(db, draft) -> Issue:
    meta = draft.meta or {}
    if "pr_number" in meta:
        raise ActionContractError("Issue 操作不能附带 PR 编号。")
    number = metadata_number(meta, "target_number", "issue_number")
    if draft.target_id is None and number is None:
        raise ActionContractError("Issue 操作必须指定明确目标。")
    query = select(Issue).where(Issue.repo_id == draft.repo_id)
    if draft.target_id:
        query = query.where(Issue.id == draft.target_id)
    if number is not None:
        query = query.where(Issue.number == number)
    item = db.execute(query).scalar_one_or_none()
    if item is None:
        raise ActionContractError("Issue 不属于当前仓库、未同步或目标编号冲突。")
    return item


def bind_new_action(db, draft):
    """Normalize and bind before adding a draft row. Never execute an action here."""
    action, target, _ = normalize_action(draft.draft_type, draft.target_type)
    draft.draft_type, draft.target_type = action, target
    if action == "label":
        labels_for(draft.meta or {})
    if target == "pull_request":
        bind_new_pr_comment(db, draft)
    elif target == "issue":
        # Retain the PR guard for attempts to label a locally known PR as an Issue.
        bind_new_pr_comment(db, draft)
        item = _issue_target(db, draft)
        draft.target_id = item.id
        draft.meta = {**(draft.meta or {}), "issue_number": item.number}
    elif draft.target_id is not None or any(k in (draft.meta or {}) for k in ("pr_number", "issue_number", "target_number")):
        raise ActionContractError("仓库级动作不接收 Issue/PR 目标。")


def issue_target_number(db, draft):
    return _issue_target(db, draft).number
