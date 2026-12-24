# ==============================================================================
# 模块名称: 动作草案与高危审批路由 (Action Drafts & Human-in-the-Loop)
# 架构定位: 安全防御层 (Safety Layer) / Web 接口层
# 核心职责:
#   1. 提供 Human-in-the-Loop (人在回路) 机制，拦截 Agent 产生的高危外部写操作 (如 GitHub 评论、打标签、关闭 Issue)。
#   2. 动作草案的创建、查询、取消与确认执行生命周期管理。
#   3. 全链路安全审计 (AuditLog) 记录，追踪“谁在何时以何种权限触发/批准了何种外部变更”。
# ==============================================================================

from datetime import datetime, timezone
from uuid import UUID
import re

import httpx

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import update, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import decrypt_token
from app.db.models import ActionDraft, AuditLog, Issue, PullRequest, Repository, User
from app.db.session import get_db
from app.schemas.action_drafts import ActionDraftConfirmResponse, ActionDraftCreateRequest, ActionDraftResponse, AuditLogResponse
from app.services.github.client import GitHubClient
from app.services.permissions import require_permission, write_audit_log

from app.services.action_contract import ActionContractError, bind_new_action, issue_target_number, labels_for, metadata_number, normalize_action
from app.services.pr_draft_binding import claim_pending

# 初始化 FastAPI 路由子模块
router = APIRouter()


class DraftDeliveryError(Exception):
    def __init__(self, status: str, kind: str, *, http_status=None, request_id=None):
        self.status = status
        self.details = {"error_kind": kind, "http_status": http_status, "request_id": request_id}
        super().__init__(kind)


class DraftPrecheckError(DraftDeliveryError):
    def __init__(self, kind: str):
        super().__init__("failed_precheck", kind)


_DEFINITE_REJECTIONS = {400, 401, 403, 404, 405, 410, 422}


def _target_number(db: Session, draft: ActionDraft) -> int | None:
    if draft.target_type == "issue":
        return issue_target_number(db, draft)
    if draft.target_type in {"pr", "pull_request"}:
        if not draft.target_id or not draft.review_head_sha:
            raise ActionContractError("PR 草稿缺少服务端版本绑定。")
        number = db.scalar(select(PullRequest.number).where(PullRequest.id == draft.target_id,
                          PullRequest.repo_id == draft.repo_id))
        supplied = metadata_number(draft.meta or {}, "pr_number", "target_number", "issue_number")
        if number is None or (supplied is not None and supplied != number):
            raise ActionContractError("无法核对已绑定的 PR 目标。")
        return number
    return None


def _receipt_error(exc: httpx.HTTPStatusError, base_url: str) -> DraftDeliveryError:
    response = exc.response
    expected, actual = httpx.URL(base_url), response.url
    raw_id = response.headers.get("x-github-request-id", "")
    request_id = raw_id if re.fullmatch(r"[a-zA-Z0-9:-]{1,100}", raw_id) else None
    expected_origin = (expected.scheme, expected.host, expected.port)
    response_origin = (actual.scheme, actual.host, actual.port)
    trusted = bool(request_id and expected_origin == response_origin)
    rejected = trusted and response.status_code in _DEFINITE_REJECTIONS
    # Do not persist raw response text (it can echo input or credentials).
    return DraftDeliveryError("failed" if rejected else "needs_reconciliation",
                              "github_rejected" if rejected else "unconfirmed_http_receipt",
                              http_status=response.status_code, request_id=request_id)


async def _execute_github_draft(db: Session, draft: ActionDraft, repo: Repository) -> dict | list:
    """Prepare locally, then make at most one remote write attempt."""
    try:
        kind, target_type, rule = normalize_action(draft.draft_type, draft.target_type)
        if target_type == "repository" and (draft.target_id or any(k in (draft.meta or {}) for k in
                                                              ("pr_number", "issue_number", "target_number"))):
            raise ActionContractError("仓库级动作不能带具体 Issue 或 PR 目标。")
        number = _target_number(db, draft) if target_type != "repository" else None
        if target_type != "repository" and number is None:
            raise ActionContractError("草稿缺少明确目标。")
        labels = labels_for(draft.meta or {}) if kind == "label" else []
    except ActionContractError as exc:
        raise DraftPrecheckError("invalid_action_or_target") from exc

    if not rule.external:
        return {"status": "recorded", "message": "仅在 DevFlow 中标记报告，无外部消息发送。"}

    try:
        token = decrypt_token(repo.github_token_encrypted, settings.token_encryption_key) if repo.github_token_encrypted else None
    except Exception as exc:
        # Local decryption: no external request has started.
        raise DraftPrecheckError("github_token_decryption_failed") from exc
    client = GitHubClient(token=token, base_url=repo.api_base_url)
    if not client.token:
        raise DraftPrecheckError("missing_github_token")
    try:
        url = httpx.URL(client.base_url)
        if url.scheme not in {"http", "https"} or not url.host:
            raise ValueError("invalid GitHub origin")
    except (ValueError, httpx.InvalidURL) as exc:
        raise DraftPrecheckError("invalid_github_url") from exc

    try:
        if kind in {"issue_comment", "pr_comment"}:
            receipt = await client.create_issue_comment(repo.owner, repo.name, number, draft.content)
        elif kind == "create_issue":
            title = draft.title or (draft.content.splitlines()[0][:120] if draft.content else "DevFlow AI Issue")
            receipt = await client.create_issue(repo.owner, repo.name, title, draft.content)
        elif kind == "close_issue":
            receipt = await client.close_issue(repo.owner, repo.name, number)
        elif kind == "label":
            receipt = await client.add_issue_labels(repo.owner, repo.name, number, labels)
        else:
            raise DraftPrecheckError("missing_executor")
    except httpx.HTTPStatusError as exc:
        raise _receipt_error(exc, client.base_url) from exc
    except httpx.TransportError as exc:
        raise DraftDeliveryError("needs_reconciliation", type(exc).__name__) from exc
    except (ValueError, httpx.DecodingError) as exc:
        raise DraftDeliveryError("needs_reconciliation", "invalid_remote_receipt") from exc
    if not isinstance(receipt, (dict, list)):
        raise DraftDeliveryError("needs_reconciliation", "invalid_remote_receipt")
    return receipt


@router.post("", response_model=ActionDraftResponse)
async def create_action_draft(
    payload: ActionDraftCreateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("draft:create")),
) -> ActionDraft:
    """
    【API 接口】创建新的动作草案并记录审计日志。

    权限要求: `draft:create` (普通开发者或系统 Agent 身份)
    业务逻辑:
      1. 验证目标仓库是否存在。
      2. 实例化 `ActionDraft`，初始状态由数据库字段默认指定为 `pending_confirmation`。
      3. 写入操作审计日志 (AuditLog)，记录是谁创建了该草案及其请求参数。
      4. 提交事务并刷新实体返回。
    """
    # 验证仓库存在性
    repo = db.get(Repository, payload.repo_id)
    if repo is None:
        raise HTTPException(status_code=404, detail="未找到仓库")

    # 创建动作草案实体
    draft = ActionDraft(
        repo_id=payload.repo_id,
        draft_type=payload.draft_type,
        target_type=payload.target_type,
        target_id=payload.target_id,
        title=payload.title,
        content=payload.content,
        risk_level=payload.risk_level,
        created_by=user.id,
        meta=payload.metadata,
    )
    try:
        bind_new_action(db, draft)
    except ActionContractError as exc:
        raise HTTPException(422, str(exc)) from exc
    db.add(draft)

    # 写入审计日志（不可逆追踪）
    write_audit_log(
        db,
        user=user,
        repo_id=draft.repo_id,
        action="action_draft.create",
        target_type=draft.target_type,
        target_id=str(draft.target_id) if draft.target_id else None,
        request_json=payload.model_dump(mode="json"),
    )
    db.commit()
    db.refresh(draft)
    return draft


@router.get("", response_model=list[ActionDraftResponse])
async def list_action_drafts(
    repo_id: UUID | None = Query(default=None),
    status: str | None = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(require_permission("repo:read")),
) -> list[ActionDraft]:
    """
    【API 接口】多条件筛选查询动作草案列表。

    查询参数:
      - `repo_id`: 可选，按所属仓库过滤。
      - `status`: 可选，按草案状态过滤 (如 `pending_confirmation`, `executed`, `cancelled`, `failed`)。
    """
    query = db.query(ActionDraft)
    if repo_id:
        query = query.filter(ActionDraft.repo_id == repo_id)
    if status:
        query = query.filter(ActionDraft.status == status)
    # 按创建时间倒序排列，限制返回最近 100 条
    return query.order_by(ActionDraft.created_at.desc()).limit(100).all()


@router.get("/audit-logs", response_model=list[AuditLogResponse])
async def list_audit_logs(
    repo_id: UUID | None = Query(default=None),
    db: Session = Depends(get_db),
    _user: User = Depends(require_permission("settings:manage")),
) -> list[AuditLog]:
    """
    【API 接口】查询系统安全审计日志列表。

    权限要求: `settings:manage` (仅管理员或高级权限用户可查看)
    """
    query = db.query(AuditLog)
    if repo_id:
        query = query.filter(AuditLog.repo_id == repo_id)
    return query.order_by(AuditLog.created_at.desc()).limit(100).all()


@router.get("/{draft_id}", response_model=ActionDraftResponse)
async def get_action_draft(
    draft_id: UUID,
    db: Session = Depends(get_db),
    _user: User = Depends(require_permission("repo:read")),
) -> ActionDraft:
    """
    【API 接口】获取单个动作草案详情。
    """
    draft = db.get(ActionDraft, draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="未找到安全草稿")
    return draft


@router.post("/{draft_id}/cancel", response_model=ActionDraftResponse)
async def cancel_action_draft(
    draft_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("draft:create")),
) -> ActionDraft:
    """
    【API 接口】取消待确认的动作草案。

    状态机流转约束:
      - 仅允许处于 `pending_confirmation` 状态的草案被取消。
      - 取消后状态变更为 `cancelled`，并写入操作审计日志。
    """
    draft = db.get(ActionDraft, draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="未找到安全草稿")
    if draft.status != "pending_confirmation":
        raise HTTPException(status_code=400, detail="只有待确认草稿可以取消")

    # 变更状态为已取消
    changed = db.execute(update(ActionDraft).where(ActionDraft.id == draft.id,
                         ActionDraft.status == "pending_confirmation").values(status="cancelled")).rowcount
    if not changed:
        db.rollback()
        raise HTTPException(409, "草稿状态已改变")
    write_audit_log(db, user=user, repo_id=draft.repo_id, action="action_draft.cancel", target_type=draft.target_type, target_id=str(draft.id))
    db.commit()
    db.refresh(draft)
    return draft


@router.post("/{draft_id}/confirm", response_model=ActionDraftConfirmResponse)
async def confirm_action_draft(
    draft_id: UUID,
    db: Session = Depends(get_db),
    user: User = Depends(require_permission("draft:approve")),
) -> dict:
    """
    【API 核心接口】人工审批确认并正式执行动作草案 (Human-in-the-Loop)。

    权限要求: `draft:approve` (需要拥有审批权限的用户)
    核心执行流程:
      1. 严格校验草案状态是否为 `pending_confirmation`。
      2. 提取所属仓库配置并尝试执行 `_execute_github_draft`。
      3. 成功流:
         - 更新草案状态为 `executed`，记录批准人 `confirmed_by` 与完成时间 `executed_at`。
         - 保存执行响应 `execution_result`，写入状态为 `success` 的审计日志。
      4. 失败流 (异常捕获防御):
         - 捕获任何第三方 API 异常，更新草案状态为 `failed`，记录错误详情 `error_message`。
         - 写入状态为 `failed` 的审计日志，防止异常吞没或事务挂起。
      5. 统一提交事务并返回执行结果与生成的审计日志 ID。
    """
    draft = db.get(ActionDraft, draft_id)
    if draft is None:
        raise HTTPException(status_code=404, detail="未找到安全草稿")
    if draft.status != "pending_confirmation":
        raise HTTPException(status_code=400, detail="只有待确认草稿可以执行")

    repo = db.get(Repository, draft.repo_id)
    if repo is None:
        raise HTTPException(status_code=404, detail="未找到仓库")

    if not claim_pending(db, draft):
        write_audit_log(db, user=user, repo_id=draft.repo_id, action="action_draft.stale",
                        target_type=draft.target_type, target_id=str(draft.id), status="failed")
        db.commit()
        raise HTTPException(409, "PR 头已改变或旧草稿无绑定，请重新评审")

    try:
        # 执行外部调用（如向 GitHub 发起真实请求）
        result = await _execute_github_draft(db, draft, repo)
        draft.status = "executed"
        draft.confirmed_by = user.id
        draft.executed_at = datetime.now(timezone.utc)
        draft.execution_result = result
        audit = write_audit_log(
            db,
            user=user,
            repo_id=draft.repo_id,
            action=f"action_draft.confirm.{draft.draft_type}",
            target_type=draft.target_type,
            target_id=str(draft.target_id or draft.id),
            status="success",
            request_json={"draft_id": str(draft.id), "draft_type": draft.draft_type},
            result_json=result if isinstance(result, dict) else {"result": result},
        )
    except Exception as exc:
        error = exc if isinstance(exc, DraftDeliveryError) else DraftDeliveryError(
            "needs_reconciliation", "unknown_execution_error",
        )
        draft.status = error.status
        draft.confirmed_by = user.id
        draft.executed_at = datetime.now(timezone.utc)
        draft.error_message = str(error)
        draft.execution_result = error.details
        audit = write_audit_log(
            db,
            user=user,
            repo_id=draft.repo_id,
            action=f"action_draft.confirm.{draft.draft_type}",
            target_type=draft.target_type,
            target_id=str(draft.target_id or draft.id),
            status=draft.status,
            request_json={"draft_id": str(draft.id), "draft_type": draft.draft_type},
            result_json=error.details,
        )

    # 提交事务并刷新返回
    db.commit()
    db.refresh(draft)
    db.refresh(audit)
    return {"draft": draft, "audit_id": audit.id}

