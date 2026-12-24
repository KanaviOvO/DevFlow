"""Read commit metadata from a trusted local Git repository. No patch bodies or remote access."""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.review_snapshot import FORMAT, MAX_BYTES, MAX_ROWS, canonical, safe_path, validate


def git(root, *args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0",
               GIT_ALLOW_PROTOCOL="", GIT_NO_LAZY_FETCH="1", GIT_OPTIONAL_LOCKS="0")
    with tempfile.TemporaryFile() as out:
        proc = subprocess.run(["git", "--no-pager", "-C", str(root), *args], env=env,
                              stdout=out, stderr=subprocess.DEVNULL, timeout=45, check=False)
        if proc.returncode:
            raise ValueError("Git 无法读取指定版本。请确认仓库可信、提交已在本地且版本有效。")
        out.seek(0)
        data = out.read(MAX_BYTES + 1)
        if len(data) > MAX_BYTES:
            raise ValueError("变更过多，请缩小提交范围。")
        return data


def snapshot(root, base, head):
    def resolve(ref):
        if not ref or ref.startswith("-") or len(ref) > 256:
            raise ValueError("版本名无效。")
        return git(root, "rev-parse", "--verify", "--end-of-options", ref + "^{commit}").decode().strip()

    right = resolve(head)
    left = resolve(base or right + "^1")
    if left == right:
        raise ValueError("两个版本相同。")
    cmd = ("diff", "--no-ext-diff", "--no-textconv", "--no-renames", "--ignore-submodules=none",
           "--no-color", "-z")
    status = git(root, *cmd, "--name-status", left, right, "--").split(b"\0")[:-1]
    if len(status) > MAX_ROWS * 2:
        raise ValueError(f"超过 {MAX_ROWS} 个文件，请缩小提交范围。")
    kinds = dict(zip(status[1::2], status[::2], strict=True))
    rows, excluded = [], 0
    for entry in git(root, *cmd, "--numstat", left, right, "--").split(b"\0")[:-1]:
        plus, minus, raw = entry.split(b"\t", 2)
        kind = kinds.pop(raw, None)
        if kind is None:
            raise ValueError("变更状态与统计不一致。")
        name = raw.decode("utf-8", errors="surrogateescape")
        if not safe_path(name):
            excluded += 1
            continue
        rows.append({"path": name, "status": kind.decode("ascii"),
                     "added": None if plus == b"-" else int(plus),
                     "deleted": None if minus == b"-" else int(minus)})
    if kinds:
        raise ValueError("变更统计缺失。")
    doc = dict(format=FORMAT, base=left, head=right, files=rows, excluded=excluded)
    validate(doc)
    return doc


def main():
    parser = argparse.ArgumentParser(description="只读导出两个本地提交之间的文件清单和增删行数。")
    parser.add_argument("--repo", type=Path, required=True)
    parser.add_argument("--base", help="比较起点，默认使用 head 的第一个父提交")
    parser.add_argument("--head", default="HEAD")
    parser.add_argument("--out", required=True, type=Path, help="新 JSON 文件，不覆盖已有文件")
    args = parser.parse_args()
    try:
        root = args.repo.resolve(strict=True)
        out = args.out.resolve()
        if out.suffix.lower() != ".json" or ".git" in (p.casefold() for p in out.parts):
            raise ValueError("请使用 .git 以外的新 JSON 文件。")
        obj = snapshot(root, args.base, args.head)
        encoded = canonical(obj)
        # Leave space for all ten 600-character notes even with JSON escaping.
        if len(encoded) > MAX_BYTES - 64 * 1024:
            raise ValueError("文件清单过大，请缩小提交范围。")
        with out.open("xb") as stream:
            stream.write(encoded)
        print(f"{obj['base'][:12]}..{obj['head'][:12]}  files={len(obj['files'])}  excluded={obj['excluded']}")
    except FileExistsError:
        parser.error("输出文件已存在，请指定新文件名。")
    except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
