import json
from pathlib import Path
import shutil
import subprocess
import sys

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.api.routes.local_reviews import router
from app.review_snapshot import FORMAT, MAX_BYTES

app = FastAPI()
app.include_router(router, prefix="/api")
client = TestClient(app)
endpoint = "/api/local-reviews"
exporter = Path(__file__).resolve().parents[3] / "scripts" / "export_review.py"


def row(path, status="M", added=1, deleted=2):
    return dict(path=path, status=status, added=added, deleted=deleted)


def doc(*files):
    return dict(format=FORMAT, base="1"*40, head="a"*40, files=list(files), excluded=0)


def send(snapshot):
    return client.post(endpoint, json=snapshot)


def test_priority_and_evidence():
    d = doc(row("backend/handlers.py"), row("migrations/v002.sql"), row("package.json"),
            row("icon.png", "A", None, None), row("schema.proto"), row("old/file.go", "D", 0, 1000))
    d["excluded"] = 1
    res = send(d)
    assert res.status_code == 200
    assert res.headers["Cache-Control"] == "no-store"
    report = res.json()
    assert {t["id"]: t["evidence"] for t in report["tasks"]} == {
        "excluded": [], "database": [1], "contract": [4], "dependency": [2],
        "removed": [5], "binary": [3], "without_tests": [0], "large": [5],
        "scope": [0, 1, 2, 3, 4, 5]
    }
    assert all(c == {"state": "pending", "note": ""} for c in report["checks"].values())


def test_test_file_delta_is_not_coverage():
    d = doc(row("service.go"), row("service_test.go"))
    assert "without_tests" not in send(d).json()["checks"]
    d["files"][1] = row("service_test.go", "D", 0, 2)
    assert "without_tests" in send(d).json()["checks"]


@pytest.mark.parametrize("path", [
    ".env", "foo/.env.production", "c:\\local.txt", "../logs", "a//b", "a\tb",
    ".git/config", "code\u202edeleted", "/tmp/data", "docs/.ssh/id_rsa", "tls/xyz.pem", "secrets/a"
])
def test_ambiguous_or_private_paths(path):
    res = send(doc(row(path)))
    assert res.status_code == 422 and path not in res.text


@pytest.mark.parametrize("snapshot", [
    doc(), doc(row("x"), row("x")), doc(row("a", "?", 0, 0)), doc(row("a", "D", 1, 0)),
    doc(row("a", "M", 0, None)), doc(row("a", "M", True, 0)),
    {**doc(row("a")), "secret": "x"}, {**doc(row("a")), "head": "HEAD"},
    {**doc(row("a")), "base": "a"*40}, {**doc(row("a")), "excluded": -3},
    doc({**row("ok.py"), "source": "secret"}), doc(row("main.js", "M", -1, -1)),
])
def test_invalid_document(snapshot):
    assert send(snapshot).status_code == 422


def test_content_limits():
    assert client.post(endpoint, content="junk").status_code == 415
    headers = {"Content-Type": "application/json"}
    assert client.post(endpoint, content=b" "*(MAX_BYTES+1), headers=headers).status_code == 413
    payload = json.dumps(doc(row("x"))).replace('"added": 1', '"added": 0, "added": 1')
    assert client.post(endpoint, content=payload, headers=headers).status_code == 422


def test_reopen_and_refuse_stale_notes():
    report = send(doc(row("x.py"))).json()
    report.pop("tasks")
    saved = {**report, "format": "devflow.review/v1"}
    report["checks"]["scope"] = {"state": "followup", "note": "缺 CI 回执"}
    assert send(saved).json()["checks"] == report["checks"]
    report["snapshot"]["files"][0]["path"] = "other.py"
    assert send(saved).status_code == 422
    report["snapshot"]["files"][0]["path"] = "x.py"
    report["checks"]["scope"]["state"] = "approved"
    assert send(saved).status_code == 422


@pytest.mark.skipif(not shutil.which("git"), reason="requires local Git")
def test_actual_git_to_report(tmp_path):
    repo = tmp_path / "工作区"
    repo.mkdir()
    def git(*args):
        return subprocess.check_output(["git", "-c", "user.name=Tester", "-c", "user.email=dev@example.test",
                                        "-c", "commit.gpgsign=false", "-C", str(repo), *args])
    git("init", "-q")
    (repo / "hello.py").write_text("print(1)\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-qm", "baseline")
    (repo / "hello.py").write_text("print(2)\n", encoding="utf-8")
    (repo / "图 表.sql").write_text("-- private source\n", encoding="utf-8")
    (repo / "logo.bin").write_bytes(b"\x00\xff")
    (repo / ".env").write_text("example=x", encoding="utf-8")
    git("add", "-f", ".")
    git("commit", "-qm", "never export commit messages")
    (repo / "untracked.py").write_text("pass\n", encoding="utf-8")
    status = git("status", "--porcelain")
    out = tmp_path / "stats.json"
    cmd = [sys.executable, "-B", str(exporter), "--repo", str(repo), "--out", str(out)]
    subprocess.run(cmd, check=True)
    raw = out.read_text(encoding="utf-8")
    d = json.loads(raw)
    assert d["excluded"] == 1
    assert len(d["files"]) == 3
    assert row("hello.py", "M", 1, 1) in d["files"]
    assert row("图 表.sql", "A", 1, 0) in d["files"]
    assert row("logo.bin", "A", None, None) in d["files"]
    assert not any(s in raw for s in [".env", "untracked", "private source", "never export", "@example"])
    assert "database" in send(d).json()["checks"]
    assert subprocess.run(cmd, capture_output=True).returncode != 0
    assert out.read_text(encoding="utf-8") == raw
    assert git("status", "--porcelain") == status
