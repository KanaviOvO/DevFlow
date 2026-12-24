"""No network, no paid retries. Replay stored scores and test failure behavior."""
from pathlib import Path
import json

import httpx
import pytest

from app.services.llm import review_lab as lab

ROOT = Path(__file__).resolve().parents[3]
DATA = ROOT / "eval/code_review"
CASES = json.loads((DATA / "cases.json").read_text(encoding="utf-8"))
TEST = [c for c in CASES if c["split"] == "test"]


def test_split_and_label_isolation():
    lab.validate_cases(CASES)
    for c in CASES:
        prompt = json.loads(lab.body(c)["messages"][1]["content"])
        assert set(prompt) == {"requirement", "path", "diff", "added_lines"}
        assert lab.body(c)["model"] == "deepseek-flash"
    assert sum(lab.bound(c) for c in TEST) < 1_000_000
    with pytest.raises(ValueError):
        lab.validate_cases(CASES[:-1])


def test_reproduce_comparison():
    real = json.loads((DATA / "flash.json").read_text(encoding="utf-8"))
    local = lab.run(TEST, "test")
    assert real["dataset"] == local["dataset"] and real["prompt_sha256"] == local["prompt_sha256"]
    assert real["summary"]["rule"] == local["summary"]["rule"]
    assert real["summary"]["model"] == lab.metrics(real["rows"], "model")
    assert real["summary"]["completed"] == 20
    for case, row in zip(TEST, real["rows"], strict=True):
        assert all(row[k] == case[k] for k in ("id", "path", "diff", "requirement", "expected"))
        lab.finding(row["model"], lab.additions(case["diff"]))
        assert row["rule"] == lab.baseline(case["diff"])
        assert row["cost_cny"] == lab.usage(dict(prompt_tokens=row["input_tokens"],
                    completion_tokens=row["output_tokens"], prompt_cache_hit_tokens=row["cache_hits"]))["cost_cny"]
    assert round(sum(r["cost_cny"] for r in real["rows"]), 8) == 0.0144492
    assert local["summary"]["model"] is None and local["summary"]["cost_cny"] is None


def test_invalid_model_output_is_not_negative():
    def handler(request):
        assert str(request.url) == lab.ENDPOINT
        return httpx.Response(200, json={
            "usage": {"prompt_tokens": 500, "prompt_cache_hit_tokens": 100, "completion_tokens": 25},
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps({
                "finding": dict(line=999, category="state", reason="bad line")})}}]})
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = lab.run(TEST[:1], "test", client)
    assert result["rows"][0]["status"] == "error"
    assert result["summary"]["model"] is None
    assert result["summary"]["cost_cny"] == 0.001004


def test_abort_and_no_response_leak():
    def handler(request):
        return httpx.Response(429, text="sensitive error")
    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        result = lab.run(TEST, "test", client)
    assert result["rows"][0]["error"] == "http_429"
    assert all(r["status"] == "skipped" for r in result["rows"][1:])
    assert result["summary"]["cost_cny"] is None and "sensitive" not in str(result)


def test_unlabelled_and_malformed():
    c = dict(TEST[0], expected=None)
    assert lab.run([c], "review")["summary"]["rule"] is None
    for bad in ["", "@@ -1 +1 @@\n-x\n+y\n+z", "@@ -5 +3 @@\n context"]:
        with pytest.raises(ValueError):
            lab.additions(bad)
    assert lab.additions("@@ -2 +2 @@\n-a\n+b\n@@ -9 +9 @@\n-c\n+d") == {2:"b", 9:"d"}
