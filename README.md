# DevFlow · AI 研发工作台

**[V4.1 Flash 代码审查实验](eval/code_review/README.md)**：从侧栏「审查评测」查看已冻结的 20 条合成案例、成本和错误分析；默认不会产生新调用。另可用 CLI 预览一个本地文件的实际变更。

**改进版**：[用自己的本地 Git 提交生成变更清单，复核证据并导出可恢复的人工记录](IMPROVEMENTS.md)。从侧栏“本地变更复核”进入；无需在线模型。

React + TypeScript + Vite 前端，Python / FastAPI 后端。支持仓库切换、流式会话、引用与反馈、多智能体计划确认、PR / Issue / CI 专项分析。无需 Go，前端只访问本项目的 API。

## 本机启动

在 DevFlow 目录运行 `.\start.ps1`，打开 [工作台](http://127.0.0.1:8011/) 或 [接口文档](http://127.0.0.1:8011/docs)。应用独立使用 `.data/devflow-local-demo.db`；停止命令 `.\stop.ps1`。如更换端口，请给启停脚本传相同的 `-Port` 参数。

启动优先使用 `backend/.venv`，其次为环境变量 `DEVFLOW_PYTHON` 指定的解释器。本机如没有独立虚拟环境，可只读复用原 Python 工程的解释器及已安装依赖；运行的代码与数据仍来自此目录。移至其他机器时创建本地环境即可：

```powershell
py -3.12 -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\start.ps1
```

默认使用 SQLite、确定性 Embedding 和离线证据，不调用付费模型。在界面选择「多智能体评审」，输入「请审查 PR #8、Issue #1 和 CI，判断能不能合并。」确认计划后查看结果。若要启用真实模型，停止后在本目录的 `.env` 中配置 `LLM_API_KEY`、`LLM_BASE_URL` 和 `LLM_MODEL`，再用 `.\start.ps1 -UseConfiguredLLM` 启动。这可能把仓库上下文发给模型供应商并产生费用。

## 前端与测试

```powershell
pnpm install --frozen-lockfile
pnpm run build
pnpm run test
# 在离线演示服务已启动时
pnpm run e2e
# 在本地虚拟环境下运行离线后端回归
.\backend\.venv\Scripts\python.exe -B scripts/test_offline.py
```

热更新使用 `pnpm run dev`（5174）。下文为原版后端课程材料，使用不同端口；历史版本对照实验需要原仓库的 Git 历史。

## 原始 Python 后端说明

基于 [xiaocqaq/DevFlow](https://github.com/xiaocqaq/DevFlow) 的提交 `a09a009aa31355fb3f1a498ef657a1f01713ab2e`。保留 FastAPI、Agent、工具、数据库、RAG、评测与测试；不需要 Node.js、npm 或独立 Web 前端。FastAPI 自带的 Swagger 文档只是可选调试工具。

## 本次二次开发：先看可复现的结果

[30 道离线对照及运行回执](docs/evidence/README.md) · [六节源码冲刺课 + 64 道盲面追问](docs/bootcamp/README.md) · [真实云调用：仅报价与手动操作](docs/MANUAL_CLOUD.md)。

先运行 `backend\.venv\Scripts\python.exe -B scripts/repro_p1_baseline.py`，再在命令末尾加 `--modified`。相同问题、相同数据，从 PR #43 回到 #42。继续用项目 venv 的 Python 运行 `scripts/offline_chain.py` 看一次完整的二轮评审，再运行 `scripts/test_offline.py`。需要 Git 完整历史复现固定上游版本；纯源码 ZIP 不包含该历史。

最新的 [可靠性补丁与复跑说明](docs/evidence/reliability-update.md)：动作与目标契约、CI 日志保留、最终证据窗口和 MCP 复用。

## Windows：启动本地 API 演示

在仓库根目录运行（需 Python 3.11 或 3.12；用 3.12 时把第一行的 `-3.11` 换成 `-3.12`）：

```powershell
py -3.11 -m venv .\backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r .\backend\requirements.txt
.\scripts\start_api.ps1
```

脚本启动一个仅监听回环地址的后端，使用 SQLite 和确定性 Embedding，自动载入演示仓库并输出 repo_id 与停止命令。此模式不访问聊天模型、不启用 Milvus，不能验证真实向量检索。8000 已占用时可指定 `-Port 8010`。

```powershell
Invoke-RestMethod 'http://127.0.0.1:8000/health'
$repo = Invoke-RestMethod 'http://127.0.0.1:8000/api/repos' | ForEach-Object { $_ } | Where-Object full_name -eq 'course-demo/devflow-sample-api' | Select-Object -First 1
$payload = @{repo_id=$repo.id; message='分析演示仓库中的 PR #8'} | ConvertTo-Json
Invoke-RestMethod 'http://127.0.0.1:8000/api/chat' -Method Post -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($payload))
```

接口定义可从 `/openapi.json` 查看，交互调试可选 `/docs`。日志在 `.data/api.err.log` 和 `.data/api.out.log`。

## 真实 LLM 或完整 RAG

只在没有根目录 `.env` 时从 `.env.example` 复制，在本机设置 `LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL`。先停止旧进程，再用 `.\scripts\start_api.ps1 -UseConfiguredLLM` 启动：它允许调用真实模型，仍用 SQLite 且不启用 Milvus。

完整 RAG 另行使用 `docker compose up -d postgres etcd minio milvus` 和配置好的 Embedding（本地 Qwen 需额外安装 `backend/requirements-local-embedding.txt` 并准备模型）；此时不要用覆盖为离线设置的演示脚本，而在 backend 目录运行 `.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000`。
