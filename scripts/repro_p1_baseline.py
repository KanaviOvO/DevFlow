"""Execute the upstream analyze_pr tool, with a tiny in-memory SQL query adapter.
Only the ORM/model dependencies are replaced; selection and citations are upstream code.
Run: python scripts/repro_p1_baseline.py
"""
import ast
import asyncio
import subprocess
import sys
from types import SimpleNamespace as Obj
from pathlib import Path
from typing import Any

root = Path(__file__).resolve().parents[1]
rev = "a09a009aa31355fb3f1a498ef657a1f01713ab2e"
modified = "--modified" in sys.argv[1:]
blob = "" if "--checkout" in sys.argv else subprocess.check_output(["git", "-C", str(root), "show", rev + ":backend/app/api/routes/chat.py"]).decode()
if modified:
    blob = (root/"backend/app/api/routes/chat.py").read_text(encoding="utf-8")
if "--checkout" in sys.argv:
    root = Path(sys.argv[sys.argv.index("--checkout")+1]).resolve(strict=True)
    blob = (root/"backend/app/api/routes/chat.py").read_text(encoding="utf-8-sig")
    modified = any(isinstance(n,ast.FunctionDef) and n.name=="chat_targets" for n in ast.walk(ast.parse(blob)))
tree = ast.parse(blob)
needed = {"analyze_pr", "chat_targets", "missing_review_target", "_ci_summary"} if modified else {"analyze_pr"}
nodes = [n for n in ast.walk(tree) if isinstance(n, (ast.AsyncFunctionDef, ast.FunctionDef)) and n.name in needed]


class Field:
    def __init__(self, name): self.name = name
    def desc(self): return self.name
    def __eq__(self, v): return lambda row: getattr(row, self.name) == v


class Query:
    def __init__(self, rows): self.rows = rows
    def options(self, *args): return self
    def filter(self, predicate): return Query([r for r in self.rows if predicate(r)])
    def order_by(self, descending): return Query(sorted(self.rows, key=lambda r: getattr(r, descending), reverse=True))
    def first(self): return next(iter(self.rows), None)


class Specialist:
    async def run(self, *_):
        return {"summary": "offline", "risk_points": [], "test_suggestions": []}


rows = [Obj(id=f"pr-{n}", repo_id="orders", created_at=n, number=n, title=str(n), body="", files=[], review_comments=[]) for n in [42, 43]]
env = dict(Any=Any, repo=Obj(id="orders", full_name="demo/orders"), db=Obj(query=lambda _: Query(rows)),
           PullRequest=Obj(repo_id=Field("repo_id"), created_at=Field("created_at"), files=None, review_comments=None),
           selectinload=lambda x:x, PRReviewAgent=Specialist, agent_context=lambda x:x, _join_items=lambda _, default:default)
if modified:
    sys.path.insert(0, str(root/"backend"))
    from app.services.review_targets import ReviewTargets, WorkflowTargetResolutionError, resolve_review_targets
    env.update(ReviewTargets=ReviewTargets, WorkflowTargetResolutionError=WorkflowTargetResolutionError,resolve_review_targets=resolve_review_targets,
               _repo_payload=lambda *_: ([],rows,[]))
exec(compile(ast.Module(body=nodes, type_ignores=[]), "selected-source:chat.py", "exec"), env)
answer = asyncio.run(env["analyze_pr"]({"message": "审查 PR #42"}, {}))
actual = answer["tool_calls"][0]["arguments"]["pr_id"]
print(("modified" if modified else ("baseline working-tree" if "--checkout" in sys.argv else "baseline commit=a09a009")) + " requested=42 actual=" + actual + " match=" + str(actual == "pr-42"))
assert actual == ("pr-42" if modified else "pr-43")
