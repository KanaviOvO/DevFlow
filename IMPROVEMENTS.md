# DevFlow 本地变更复核

把一个实际问题做完：发布前拿到两个提交，如何整理每项核对的依据、保存待办，并避免把旧意见带到新提交？新增只读 Git 清单 → 本地 FastAPI 规则 → React 人工复核 → 可重新载入的 JSON。与演示 PR、向量库、模型回答相互独立。保留原上游和二次开发说明，原工程不变。

## 用自己的提交跑一次

在副本 DevFlow 根目录打开 PowerShell。此机可复用已有 Python 解释器，不需要复制密钥、仓库或数据库。在别的电脑请先按 README 安装前后端依赖并执行 pnpm run build。

```powershell
$py = (Resolve-Path '../../devflow-python-api/backend/.venv/Scripts/python.exe').Path
# 换成有至少两次提交的本地 Git 仓库；输出到副本当前目录，不会覆盖已存在的文件
& $py -B scripts/export_review.py --repo "D:\work\my-project" --out review.json
.\start.ps1 -Port 18371
```

打开 [变更复核](http://127.0.0.1:18371/#local-review)，或在侧栏选择“本地变更复核”。检查 JSON 中的文件名能否在本地展示，再导入。用路径搜索定位证据，在“人工复核备注”记录测试和负责人，逐条选择“已核对”或“需跟进”，导出记录。在新页面导入下载的 JSON 可继续处理；换提交应导入新的原始清单。完成后执行 `.\stop.ps1 -Port 18371`。

- 默认比较 HEAD 与第一个父提交；可追加 `--base v1.0 --head main`。直接比较两个提交树，不是自动查找合并基点。不包含未提交改动。指定仓库必须是可信、提交已完整下载的本地仓库。
- CLI 用只读 Git 命令解析固定提交 ID；关闭外部 diff、textconv、重命名推断和远程协议。NUL 分隔处理特殊路径，状态与行数按路径核对；重命名算删除 + 新增，二进制不报告行数。空变更、无可见文件、超 1500 个路径等情况停止，不悄悄截断。
- 只导出相对路径、状态、行数和版本标识，无作者、提交消息、源码、远端地址。排除常见密钥等路径并显示遗漏计数；不是通用脱敏器，项目结构、文件名及人工备注仍可能敏感，勿随意外发。服务端不接受本机仓库路径，不执行 Git。仅使用本机服务。
- POST /api/local-reviews 接受 application/json。逐块限制 2 MiB，拒绝重复字段、非法路径、重复路径、负行数和额外字段。只在内存解析，响应不缓存，不调用 LLM。快照校验值用于发现意外错配，不是身份签名，勿信任未知来源的人工意见。
- 路径和规模规则覆盖迁移、接口、部署、依赖、大文件、二进制、删除等变更；“测试文件未变更”是全局文件名启发式，并不证明缺测试或覆盖率。导入复核记录时重算规则，核对版本与快照摘要，不接受外部规则结论。核对完成不代表测试通过或可自动合并。
- 复核记录只在页面内存和用户主动下载的 JSON 中。离开页面、关闭或刷新前先导出。无跨用户审计、多人协作或生产 SLA。

## 代码与复验

- [CLI](scripts/export_review.py) · [清单协议](backend/app/review_snapshot.py) · [规则及 API](backend/app/api/routes/local_reviews.py) · [React 复核页](frontend/src/LocalReview.tsx)
- [后端测试](backend/app/tests/test_local_review.py) 包含临时 Git 仓库的真实提交、中文文件名、二进制、隐藏项、覆盖保护、异常输入及记录错配。临时数据仅作功能测试。

```powershell
& $py -B scripts/test_offline.py -p no:cacheprovider --tb=short
pnpm test
pnpm run build
# 已在 18371 启动副本后运行，需要本地 Edge
$env:DEVFLOW_PORT = '18371'
pnpm run e2e:review
```

本机验证：离线 Python 套件 321 passed（1 个依赖弃用警告），前端已有 SSE 测试 2/2，TypeScript + Vite 构建通过，Edge 完成快照导入、筛选、状态切换、导出、重载、错配拦截与 390px 宽度验证。结果只说明相应测试成立，不是线上数据或用户效果。
