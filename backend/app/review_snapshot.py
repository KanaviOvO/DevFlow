"""Shared wire contract for the offline Git exporter and the local review API."""
from __future__ import annotations

import json
import re
from hashlib import sha256
from pathlib import PurePosixPath
from unicodedata import category

MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS = 1500
FORMAT = "devflow.git-stat/v1"


def safe_path(name: str) -> bool:
    """Reject ambiguous representations and skip common private metadata."""
    if not isinstance(name, str) or not name or len(name) > 400 or "\\" in name or ":" in name:
        return False
    if any(category(c).startswith("C") or c in "\u2028\u2029" for c in name):
        return False
    parts = name.casefold().split("/")
    if any(p in {"", ".", "..", ".git", ".ssh", ".aws", ".gnupg", "secrets", ".npmrc", ".pypirc"} for p in parts):
        return False
    return not any(
        p.startswith((".env", "credentials.", "id_rsa", "id_ed25519"))
        or p.endswith((".key", ".p12", ".pem", ".pfx", ".jks", ".kdbx"))
        for p in parts
    )


def check(condition, message="快照结构不正确，请重新导出。"):
    if not condition:
        raise ValueError(message)


def exact(obj, names):
    check(type(obj) is dict and set(obj) == set(names))


def validate(snapshot):
    exact(snapshot, ("format", "base", "head", "files", "excluded"))
    check(snapshot["format"] == FORMAT, "不兼容的快照版本。")
    for oid in [snapshot["base"], snapshot["head"]]:
        check(isinstance(oid, str) and re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})", oid))
    check(len(snapshot["base"]) == len(snapshot["head"]) and snapshot["base"] != snapshot["head"])
    rows, excluded = snapshot["files"], snapshot["excluded"]
    check(type(excluded) is int and 0 <= excluded <= MAX_ROWS)
    check(type(rows) is list and 0 < len(rows) <= MAX_ROWS - excluded, "没有可用变更或文件过多，请缩小提交范围。")
    seen = set()
    for row in rows:
        exact(row, ("path", "status", "added", "deleted"))
        path = row["path"]
        check(safe_path(path) and path not in seen, "文件路径不合规或重复。")
        seen.add(path)
        check(row["status"] in ("A", "D", "M", "T"))
        plus, minus = row["added"], row["deleted"]
        if plus is None and minus is None:
            continue
        check(all(type(n) is int and 0 <= n <= 100_000_000 for n in (plus, minus)))
        check((row["status"] != "A" or minus == 0) and (row["status"] != "D" or plus == 0))


def canonical(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def digest(data):
    return sha256(canonical(data)).hexdigest()


def file_class(path):
    path = PurePosixPath(path.casefold())
    name = path.name
    if set(path.parts) & {"test", "tests", "__tests__", "spec", "specs"} or re.search(
        r"(^test_|_test\.|\.test\.|\.spec\.|test\.java$)", name
    ):
        return "test"
    if path.suffix == ".sql" or set(path.parts) & {"migration", "migrations", "alembic"}:
        return "database"
    if path.suffix in {".proto", ".graphql", ".gql"} or name.startswith(("openapi.", "swagger.")):
        return "contract"
    if name in {"pyproject.toml", "requirements.txt", "package.json", "pnpm-lock.yaml", "package-lock.json",
                "yarn.lock", "poetry.lock", "go.mod", "go.sum", "cargo.lock", "cargo.toml", "uv.lock"}:
        return "dependency"
    if name.startswith(("dockerfile", "compose.")) or ".github/workflows/" in path.as_posix():
        return "deploy"
    if path.suffix in {".py", ".ts", ".tsx", ".go", ".js", ".jsx", ".rs", ".java", ".c", ".cpp",
                       ".vue", ".kt", ".mjs", ".cs", ".rb", ".php", ".swift", ".sh"}:
        return "source"
    return "other"
