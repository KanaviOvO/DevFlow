"""Repository-scoped target binding; selection does not require an LLM or a database."""
from dataclasses import dataclass
from typing import Any
import re

from app.services.ci_status import ci_outcome, is_adverse_ci


class WorkflowTargetResolutionError(ValueError):
    """A named or planned target cannot safely be resolved."""


PATTERNS = {
    "pull_request": (r"(?<![a-z0-9_])(?:pr|pull[\s_-]*request|合并请求)\s*(?:[#＃]|no\.?|number|编号|id)?\s*(\d+)",),
    "workflow_run": (r"(?<![a-z0-9_])(?:ci(?:\s*运行)?|workflow[\s_-]*run|工作流运行|流水线)\s*(?:[#＃]|no\.?|number|编号|id)?\s*(\d+)",
                     r"(?<![a-z0-9_])run\s*(?:#|＃|id)\s*(\d+)"),
}
LATEST = re.compile(r"最新|最近|最近一次|latest|newest|most recent", re.I)
FAILURE = re.compile(r"失败|failed|failure|failing", re.I)


def requested_number(message, kind):
    numbers = {int(n) for pattern in PATTERNS[kind] for n in re.findall(pattern, message, re.I)}
    if len(numbers) > 1:
        raise WorkflowTargetResolutionError("ambiguous_target: multiple explicit targets of the same type")
    return next(iter(numbers), None)


def _combine(explicit, argument):
    if argument is None:
        return explicit
    if isinstance(argument, bool) or not str(argument).isdigit() or int(argument) < 1:
        raise WorkflowTargetResolutionError("invalid_target_number")
    arg = int(argument)
    if explicit is not None and explicit != arg:
        raise WorkflowTargetResolutionError("target_argument_conflict")
    return arg


def _ts(row):
    stamp = getattr(row, "updated_at", None) or getattr(row, "created_at", None)
    return (str(stamp or ""), int(getattr(row, "github_run_id", None) or getattr(row, "number", 0) or 0))


def _by_number(rows, n, field, label):
    matches = [r for r in rows if getattr(r, field, None) == n]
    if len(matches) != 1:
        raise WorkflowTargetResolutionError(f"当前仓库未找到唯一 {label} #{n}，不会回退到最新对象。")
    return matches[0]


def verified_for(pr, run):
    if pr is None or run is None or str(pr.repo_id) != str(run.repo_id):
        return False
    head, tested = getattr(pr, "head_sha", None), getattr(run, "head_sha", None)
    if not head or not tested or tested not in (head, getattr(pr, "merge_sha", None)):
        return False
    return any(isinstance(ref, dict) and ref.get("number") == pr.number and ref.get("head_sha") == head
               for ref in getattr(run, "pr_heads", None) or [])


@dataclass
class ReviewTargets:
    pr: Any = None
    run: Any = None
    gap: str | None = None
    matched_runs: tuple = ()

    def binding(self, repo_id):
        return {"repo_id": str(repo_id), "pr_number": getattr(self.pr, "number", None),
                "head_sha": getattr(self.pr, "head_sha", None), "merge_sha": getattr(self.pr, "merge_sha", None),
                "run_number": getattr(self.run, "github_run_id", None), "tested_sha": getattr(self.run, "head_sha", None),
                "run_attempt": getattr(self.run, "run_attempt", None),
                "ci_status": getattr(self.run, "status", None), "ci_conclusion": getattr(self.run, "conclusion", None),
                "ci_outcome": ci_outcome(self.run) if self.run else None, "gap": self.gap}


def resolve_review_targets(repo_id, prs, runs, message, *, pr_number=None, run_number=None):
    prs = [p for p in prs if str(p.repo_id) == str(repo_id)]
    runs = [r for r in runs if str(r.repo_id) == str(repo_id)]
    pn = _combine(requested_number(message, "pull_request"), pr_number)
    rn = _combine(requested_number(message, "workflow_run"), run_number)
    latest = bool(LATEST.search(message))
    pr = _by_number(prs, pn, "number", "PR") if pn is not None else None
    if pr is None and latest and re.search(r"(?<![a-z0-9_])(?:pr|pull[\s_-]*request)|合并请求", message, re.I):
        pr = max(prs, key=_ts, default=None)
    run = _by_number(runs, rn, "github_run_id", "CI") if rn is not None else None
    if pr is not None:
        matches = tuple(r for r in runs if verified_for(pr, r))
        if run is not None and not verified_for(pr, run):
            return ReviewTargets(pr, None, "ci_unverified", ())
        if not matches:
            return ReviewTargets(pr, None, "ci_unverified" if runs else "ci_missing")
        selected = run or max(matches, key=_ts)
        outcomes = {ci_outcome(r) for r in matches}
        gap = "ci_incomplete" if "pending" in outcomes else ("ci_outcome_unknown" if "unknown" in outcomes else None)
        return ReviewTargets(pr, selected, gap, matches)
    if run is None and latest and re.search(r"\bci\b|流水线|工作流|workflow|run", message, re.I):
        candidates = [r for r in runs if is_adverse_ci(r)] if FAILURE.search(message) else runs
        run = max(candidates, key=_ts, default=None)
    return ReviewTargets(None, run, None if run is not None else "target_required", ())
