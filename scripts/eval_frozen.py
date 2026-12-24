"""Paired offline evidence-contract regression. Never loads provider keys or models."""
import argparse
import ast
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace as Row

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.services.review_targets import WorkflowTargetResolutionError, resolve_review_targets
from app.services.rag.answer_gate import evaluate_answer_gate

BASE = "a09a009aa31355fb3f1a498ef657a1f01713ab2e"
SUITE = ROOT / "docs/evidence/frozen_cases.json"
SUITE_SHA = "818170e16de23f180207c9c61c1a9f48477500130db96c0f281bc1895dfd791f"


def upstream(path):
    git = shutil.which("git")
    if not git:
        raise SystemExit("Git executable missing from PATH; the offline comparison needs the pinned upstream commit.")
    try:
        return subprocess.check_output([git, "-C", str(ROOT), "show", f"{BASE}:{path}"],
                                       stderr=subprocess.PIPE).decode("utf-8")
    except subprocess.CalledProcessError:
        raise SystemExit(f"Missing pinned upstream object {BASE}:{path}; use the repository with its Git history.") from None


class Field:
    def __init__(self, name):
        self.name = name

    def __eq__(self, value):
        return lambda row: getattr(row, self.name) == value

    def desc(self):
        return self.name


class Query:
    """Only the read-only fake ORM operations actually used in the upstream expressions."""
    def __init__(self, rows):
        self.rows = rows

    def options(self, *args):
        return self

    def filter(self, *predicates):
        return Query([row for row in self.rows if all(p(row) for p in predicates)])

    def order_by(self, field):
        return Query(sorted(self.rows, key=lambda row: getattr(row, field), reverse=True))

    def first(self):
        return next(iter(self.rows), None)


def baseline_selectors():
    path = "backend/app/api/routes/chat.py"
    tree = ast.parse(upstream(path))
    expressions = []
    for function, name in (("analyze_pr", "pr"), ("analyze_ci", "run")):
        func = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == function)
        stmt = next(n for n in func.body if isinstance(n, ast.Assign) and n.targets[0].id == name)
        expressions.append(compile(ast.Expression(stmt.value), path, "eval"))
    return expressions


def select(which, case, selectors):
    world = case["world"]
    prs = [Row(**p, created_at=p["created_day"]) for p in world["prs"]]
    runs = [Row(**r, updated_at=r["updated_day"], created_at=r["updated_day"]) for r in world["runs"]]
    if which == "upstream":
        model = Row(files=0, review_comments=0, repo_id=Field("repo_id"), created_at=Field("created_at"))
        runmodel = Row(repo_id=Field("repo_id"), conclusion=Field("conclusion"), created_at=Field("created_at"))
        env = dict(db=Row(query=lambda m: Query(prs if m is model else runs)), PullRequest=model, WorkflowRun=runmodel,
                   selectinload=lambda _: None, repo=Row(id=world["repo"]))
        pr, run = (eval(code, {"__builtins__": {}}, env) for code in selectors)
        gap = None
    else:
        try:
            res = resolve_review_targets(world["repo"], prs, runs, case["question"])
            pr, run, gap = res.pr, res.run, res.gap
        except WorkflowTargetResolutionError as exc:
            pr, run, gap = None, None, str(exc)
    return pr, run, gap


def observe(case, variant, gate, selectors):
    world, gold = case["world"], case["gold"]
    if case["group"] == "rag":
        hits = world["evidence"]
        decision = gate(case["question"], hits)
        ids = decision.get("accepted_evidence_ids", [item["id"] for item in hits] if decision["decision"] == "answer" else [])
        out = {"decision": decision["decision"], "evidence_ids": ids, "reason": decision["reason"]}
        passed = out["decision"] == gold["decision"] and set(ids) == set(gold["evidence_ids"])
    else:
        pr, run, gap = select(variant, case, selectors)
        pn, rn = getattr(pr, "number", None), getattr(run, "github_run_id", None)
        out = {"pr_number": pn, "run_number": rn, "gap": gap}
        if case["group"] == "target":
            passed = (pn, rn) == (gold["pr_number"], gold["run_number"])
        else:
            # Review rows score only evidence/decision inputs under an explicit offline policy.
            # Not the production planner, synthesis, or a proxy for single/multi-agent quality.
            blockers = [i["number"] for i in world["issues"] if i["pr_number"] == pn and i["state"] == "open" and "release-blocker" in i["labels"]]
            failed = getattr(run, "conclusion", None) == "failure"
            status = "hold" if failed or blockers else ("review" if run and pr and world["issues_complete"] else "insufficient")
            ids = ([f"PR:{pn}"] if pr else []) + ([f"CI:{rn}"] if run else []) + [f"ISSUE:{n}" for n in blockers]
            out.update(status=status, evidence_ids=ids)
            passed = status == gold["status"] and set(ids) == set(gold["evidence_ids"])
    return {**out, "pass": passed}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--out", type=Path, default=ROOT / "docs/evidence/offline_results.json")
    args = p.parse_args()
    # Normalize checkout line endings for reproducible dataset identity on Windows.
    raw = SUITE.read_bytes().replace(b"\r\n", b"\n")
    digest = hashlib.sha256(raw).hexdigest()
    if digest != SUITE_SHA:
        sys.exit(f"Frozen suite digest changed: {digest}; version the suite, do not overwrite previous scores.")
    cases = json.loads(raw)["cases"]
    assert len(cases) == len({c["id"] for c in cases}) == 30
    groups = ("target", "rag", "review")
    for g in groups:
        assert [sum(c["group"] == g and c["split"] == s for c in cases) for s in ("dev", "holdout")] == [6, 4]
    gate_ns = {}
    exec(compile(upstream("backend/app/services/rag/answer_gate.py"), "upstream_gate", "exec"), gate_ns)
    selectors = baseline_selectors()
    rows = []
    for c in cases:
        rows.append({k: c[k] for k in ("id", "group", "split", "question", "gold")} | {
            v: observe(c, v, gate, selectors) for v, gate in (("upstream", gate_ns["evaluate_answer_gate"]), ("patched", evaluate_answer_gate))
        })
    summary = {}
    for variant in ("upstream", "patched"):
        counts = {f"{g}/{s}": f"{sum(r[variant]['pass'] for r in rows if r['group']==g and r['split']==s)}/{sum(1 for r in rows if r['group']==g and r['split']==s)}" for g in groups for s in ("dev", "holdout")}
        rag = [r for r in rows if r["group"] == "rag"]
        for label, pred, bad in (
                ("false_allow", lambda r: r["gold"]["decision"] != "answer", lambda r: r[variant]["decision"] == "answer"),
                ("false_refuse", lambda r: r["gold"]["decision"] == "answer", lambda r: r[variant]["decision"] != "answer")):
            bucket = [r for r in rag if pred(r)]
            counts[f"rag/{label}"] = f"{sum(bad(r) for r in bucket)}/{len(bucket)}"
        summary[variant] = counts
    report = {"dataset_sha256": digest, "upstream_commit": BASE, "kind": "offline evidence contract; synthetic, candidate hits supplied",
              "measurement_boundary": "target=real pinned Chat ORM selections vs current resolver; rag=production gate vs production gate; review=same deterministic offline scoring policy on each selector. No model, no retrieval ranking, no end-to-end model grades.",
              "paid_model_results": "not_run", "summary": summary, "cases": rows}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8", newline="\n")
    print(json.dumps(summary, ensure_ascii=False))
    return int(any(not r["patched"]["pass"] for r in rows))


if __name__ == "__main__":
    sys.exit(main())
