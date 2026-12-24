"""Bounded, stateless change review. No Git commands, server paths, DB or model calls."""
import json

from fastapi import APIRouter, HTTPException, Request, Response

from app.review_snapshot import MAX_BYTES, check, digest, exact, file_class, validate

router = APIRouter()
POLICY = "release-review/v1"

RULES = {
    "database": ("数据变更", "先在预发布环境演练迁移与回退，核对新旧读写路径是否兼容。"),
    "contract": ("接口契约", "确认存量调用方仍能使用旧字段，并复查客户端生成与兼容测试。"),
    "deploy": ("构建与发布", "核对执行条件、部署范围和回退版本。"),
    "dependency": ("依赖变更", "核对依赖范围及锁文件，确认干净环境能够重建。"),
    "removed": ("删除或类型变更", "检查原路径引用与打包清单。重命名按删除和新增分别计入。"),
    "binary": ("二进制文件", "行数不可用，请核对来源与产物版本。"),
    "without_tests": ("代码变更未伴随测试文件变更", "按路径识别，不判断覆盖率。补充本次实际执行的回归结果。"),
    "large": ("大范围编辑", "单个文件增删合计至少 400 行。核查是否为生成物，必要时拆分审阅。"),
    "scope": ("核对变更范围", "逐一核对下列路径与需求；没有内容差异或持续集成结果，不能推导是否可合并。"),
}


def build_report(snapshot):
    validate(snapshot)
    files = snapshot["files"]
    tags = [file_class(f["path"]) for f in files]
    tasks = []
    if snapshot["excluded"]:
        tasks.append(dict(id="excluded", title=f"未纳入 {snapshot['excluded']} 个文件",
                          advice="快照隐去了部分路径，请在本地仓库人工核实未纳入的变更。", evidence=[]))
    rules = {
        "database": lambda r, t: t == "database",
        "contract": lambda r, t: t == "contract",
        "deploy": lambda r, t: t == "deploy",
        "dependency": lambda r, t: t == "dependency",
        "removed": lambda r, t: r["status"] in ("D", "T"),
        "binary": lambda r, t: r["added"] is None,
        "without_tests": lambda r, t: t == "source" and r["status"] != "D",
        "large": lambda r, t: (r["added"] or 0) + (r["deleted"] or 0) >= 400,
        "scope": lambda r, t: True,
    }
    if any(tag == "test" and row["status"] != "D" for row, tag in zip(files, tags)):
        del rules["without_tests"]
    for rule, match in rules.items():
        evidence = [i for i, (row, tag) in enumerate(zip(files, tags)) if match(row, tag)]
        if evidence:
            title, advice = RULES[rule]
            tasks.append(dict(id=rule, title=title, advice=advice, evidence=evidence))
    return dict(snapshot=snapshot, fingerprint=digest(snapshot), policy=POLICY, tasks=tasks)


def unique(pairs):
    obj = dict(pairs)
    check(len(obj) == len(pairs), "快照字段重复。")
    return obj


def read_report(raw):
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique)
    if type(data) is dict and data.get("format") == "devflow.review/v1":
        exact(data, ("format", "snapshot", "fingerprint", "policy", "checks"))
        report = build_report(data["snapshot"])
        check(data["policy"] == POLICY and data["fingerprint"] == report["fingerprint"],
              "规则版本或快照校验值不匹配，请重新导入原始快照。")
        checks = data["checks"]
        exact(checks, [t["id"] for t in report["tasks"]])
        for item in checks.values():
            exact(item, ("state", "note"))
            check(item["state"] in ("pending", "checked", "followup"))
            check(isinstance(item["note"], str) and len(item["note"]) <= 600)
            item["note"].encode("utf-8")
    else:
        check(len(raw) <= MAX_BYTES - 64 * 1024, "请缩小比较范围以预留复核记录空间。")
        report = build_report(data)
        checks = {t["id"]: {"state": "pending", "note": ""} for t in report["tasks"]}
    return {**report, "checks": checks}


@router.post("/local-reviews")
async def review(request: Request, response: Response):
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "仅接受 JSON 快照。")
    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > MAX_BYTES:
            raise HTTPException(413, "快照超过 2 MiB，请缩小比较范围。")
        payload.extend(chunk)
    response.headers["Cache-Control"] = "no-store"
    try:
        return read_report(payload)
    except (ValueError, RecursionError, OverflowError) as exc:
        detail = str(exc) if type(exc) is ValueError and str(exc).endswith("。") else "无法读取快照，请检查文件格式。"
        raise HTTPException(422, detail) from None
