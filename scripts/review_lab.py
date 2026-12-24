"""DevFlow review lab: offline by default. Write a new report, never overwrite one."""
import argparse
from contextlib import nullcontext
from decimal import Decimal
import json
import os
from pathlib import Path
import re
import sys

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
from app.services.llm.review_lab import bound, require, run, validate_cases, payload, MODEL
from app.review_snapshot import safe_path
from export_review import git, snapshot


def git_case(repo, base, head, path, requirement):
    require(safe_path(path) and path.endswith((".py", ".go", ".ts", ".tsx", ".js", ".sql")),
            "仅支持单个明确指定的业务源文件")
    meta = snapshot(repo, base, head)
    require(any(r["path"] == path and r["status"] in ("A", "M") and r["added"]
                for r in meta["files"]), "文件不在可读变更列表中")
    raw = git(repo, "--literal-pathspecs", "diff", "--no-ext-diff", "--no-textconv", "--no-renames",
              "--no-color", "--unified=3", meta["base"], meta["head"], "--", path).decode()
    start = raw.find("\n@@ ")
    require(start >= 0 and not re.search(r"\b120000\b", raw[:start]), "无法解析补丁或不支持符号链接")
    diff = raw[start+1:].rstrip("\n")
    # No hunk suffix (often contains a function signature) needed by the evaluator.
    diff = re.sub(r"(?m)^(@@ [^@]+ @@).*", r"\1", diff)
    case = dict(id=meta["head"][:12], path=path, requirement=requirement, diff=diff, expected=None)
    payload(case)
    return case


def main():
    p = argparse.ArgumentParser(description="对合成评测集或指定 Git 文件执行正确性审查；默认离线。")
    p.add_argument("--split", choices=["dev", "test"], default="test")
    p.add_argument("--live", action="store_true", help="显式付费调用 DeepSeek Flash")
    p.add_argument("--env-file", type=Path, default=ROOT / ".env", help="只读取 LLM_API_KEY")
    p.add_argument("--budget", type=Decimal, default=Decimal("1"))
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--repo", type=Path)
    p.add_argument("--base")
    p.add_argument("--head", default="HEAD")
    p.add_argument("--path")
    p.add_argument("--requirement")
    p.add_argument("--approve", help="真实代码外发前须提供离线报告 dataset 全部摘要")
    args = p.parse_args()
    try:
        if args.repo:
            cases = [git_case(args.repo.resolve(strict=True), args.base, args.head, args.path, args.requirement)]
            split = "review"
        else:
            require(not (args.path or args.requirement or args.approve or args.base or args.head != "HEAD"),
                    "审查真实文件请指定 --repo")
            all_cases = json.loads((ROOT / "eval/code_review/cases.json").read_text(encoding="utf-8"))
            validate_cases(all_cases)
            split = args.split
            cases = [c for c in all_cases if c["split"] == split]
        require(args.out.suffix.lower() == ".json" and ".git" not in args.out.parts, "请指定新 JSON 文件")
        require(not args.out.exists(), "报告已存在，请换一个文件名")
        context = nullcontext()
        if args.live:
            if split == "review":
                require(args.approve == run(cases, split)["dataset"], "先离线核查该文件及需求，再用 --approve 确认完整摘要")
            text = json.dumps([payload(c) for c in cases], ensure_ascii=False)
            require(not re.search(r"sk-[a-zA-Z0-9_-]{16,}|-----BEGIN .*PRIVATE KEY|(?i:password|token|api_key)\s*[:=]\s*['\"]\S{6,}", text),
                    "疑似敏感信息，已停止外发。")
            reserve = Decimal(sum(bound(c) for c in cases)) / 1_000_000
            require(args.budget.is_finite() and reserve <= args.budget <= 1 and len(cases) <= 20,
                    "超出本次预算或数量限制")
            key = os.environ.get("LLM_API_KEY") or dotenv_values(args.env_file, interpolate=False).get("LLM_API_KEY")
            require(key and key.startswith("sk-") and key.isascii() and not re.search(r"\s", key),
                    "请在指定的本地环境文件中配置 DeepSeek LLM_API_KEY")
            print(f"{MODEL}: {len(cases)} calls maximum; peak estimate reserve CNY {reserve}", flush=True)
            context = httpx.Client(headers={"Authorization": "Bearer " + key}, timeout=50,
                                   trust_env=False, follow_redirects=False)
        with args.out.open("x", encoding="utf-8") as f, context as client:
            def notify(row):
                print(row["id"], row["error"] or row["status"], row["latency_ms"], flush=True)
            report = run(cases, split, client, notify)
            json.dump(report, f, ensure_ascii=False, indent=2)
        print("dataset:", report["dataset"])
        print(json.dumps(report["summary"], ensure_ascii=False))
        return 2 if args.live and report["summary"]["completed"] != len(cases) else 0
    except (ValueError, OSError, KeyError, TypeError) as exc:
        p.error(str(exc) if type(exc) is ValueError else "输入、环境或文件错误，请检查参数。")


if __name__ == "__main__":
    sys.exit(main())
