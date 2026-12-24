"""Classify an observed run, not a repository's required checks."""
from collections.abc import Mapping

ACTIVE = {"queued", "in_progress", "waiting", "pending", "requested"}
ACCEPTABLE = {"success", "neutral", "skipped"}
ADVERSE = {"failure", "timed_out", "cancelled", "action_required", "startup_failure", "stale"}


def ci_outcome(run):
    field = run.get if isinstance(run, Mapping) else lambda key: getattr(run, key, None)
    status, conclusion = field("status"), field("conclusion")
    if status in ACTIVE:
        return "pending"
    if status == "completed":
        if conclusion in ACCEPTABLE:
            return "completed_acceptable"
        if conclusion in ADVERSE:
            return "completed_adverse"
    return "unknown"


def is_adverse_ci(run) -> bool:
    return ci_outcome(run) == "completed_adverse"


def adverse_ci_clause(status_column, conclusion_column):
    """SQL equivalent of is_adverse_ci; keep filters and in-memory consumers aligned."""
    return (status_column == "completed") & conclusion_column.in_(sorted(ADVERSE))
