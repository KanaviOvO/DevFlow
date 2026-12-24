# P1 实验记录：为什么点名 #42 却审到了 #43

**先复现，再修。** 故障不在模型口才上：上游普通聊天的 `analyze_pr` 按创建时间倒序（PullRequest.created_at.desc()）选第一条记录，然后把这条记录送给 PR Agent，最终引用自然对应 #43。上游已有工作流的编号校验并不等于普通聊天也有同样的校验。

## 1. 最小对照（项目根目录，PowerShell）

输入固定为同仓 PR #42 和创建得更晚的 #43，用户问 #42。脚本从本地 Git 对象 `a09a009aa31355fb3f1a498ef657a1f01713ab2e` 读取原始 `chat.py`，用 AST 执行其中的真实工具函数；只以小型内存查询适配器和确定性 specialist 代替外部依赖。不需要 checkout、服务器、密钥或其他仓库。下面 exit 0 表示观察到了该模式**预期**的结果，基线的 False 正是错误：

```powershell
py -3 -B scripts/repro_p1_baseline.py
# baseline commit=a09a009 requested=42 actual=pr-43 match=False
py -3 -B scripts/repro_p1_baseline.py --modified
# modified requested=42 actual=pr-42 match=True
```

## 2. 从精确选中 PR 到证明 CI 属于本轮发布

1. 看 `backend/app/services/review_targets.py:resolve_review_targets`。先以 `repo_id` 隔离数据，再核对用户编号与工具参数；点名目标不存在/多目标冲突不选 latest。只有明确要求“最新 PR”才走 latest。普通聊天、DAG 节点及直接 PR 评审 API 共用关联规则。
2. 看同文件的 `verified_for`：GitHub 的 WorkflowRun 必须属于同一仓库；`pull_requests[]` 同时记录 PR 编号和该次关联的原始 head；被测 SHA 又必须与当前 PR head 或本地同步的本次 merge SHA 一致。仅仅“同分支”“同编号但旧版本”“相同 SHA 但未证明 PR 关联”都不够。历史数据没这些字段就显示证据缺口，而非猜值。
3. 看 `backend/app/services/repos_sync.py` 的 PR/run 同步，以及 `db/review_schema.py`：同步保存 GitHub 身份字段，迁移只加可空列。一次 CI 重跑的 attempt 已变时不复用旧日志。最后一个 run 并不代表组织要求的所有必需检查已通过。
4. 看 `api/routes/chat.py:_build_engineering_workflow_runtime`、`services/agents/planner_agent.py` 和 `workflow_orchestrator.py`。计划保存 `review_target`；二轮沿用原绑定。确认或后续节点看到对象/head/run/attempt 与计划不同就拒绝用新材料冒充旧证据。不能验证 CI 时，PR Agent 输出明确的暂缓结论。
5. 确认 vs 发布是两道门：确认任务图授权的是**读证据、执行评审**；确认 PR 评论草稿才尝试外部写入。两者的状态不是同一个字段。

## 3. 为什么审批不会把老评论发到刚更新的 PR

- `services/pr_draft_binding.py:bind_new_pr_comment`：创建时根据仓库 + PR UUID/编号读本地 PR 表。服务器记录只读的 `review_head_sha`；如果调用方传了报告 ID 或所依据的 head，还要核对实际持久化的报告绑定/本地版本。聊天创建时在送给 SafetyAgent 之前先以相同目标限制草稿正文及引用。
- `claim_pending`：在同一条 SQL UPDATE 中要求“仍 pending + PR 属于此仓库/目标 + 原始 head 仍匹配”。只有影响一行的审批者取得发送权；先提交 `executing` 再发出调用。另一个仍持有过时 pending ORM 对象的会话也领不到。
- 未审批不调用写适配器；已失效/历史无 pin 的草稿变 `stale`，审计、HTTP 409，不发；已执行的重复审批 HTTP 400；两个会话的竞争失败也可能返回 409。pending 阶段不是已发送、executing 也不是发送成功。
- **边界：** head 对照的是最近同步的本地 GitHub 快照，不是 GitHub 评论 API 的远程 compare-and-swap；远端在最后一次同步之后更新仍可能有时间差。网络调用成功但本地进程在记账前崩溃可能留下 executing；不要自动重发，先按外部记录人工对账。本实验没有发真实评论。

## 4. 可重复 SQLite 验证（项目根目录，PowerShell）

```powershell
Set-Location backend
$env:DATABASE_URL='sqlite://'; $env:MILVUS_ENABLED='false'
.\.venv\Scripts\python.exe -B -m pytest -q app/tests/test_pr_draft_binding.py app/tests/test_review_targets.py app/tests/test_workflow_orchestrator.py app/tests/test_repos_sync.py app/tests/test_pr_review_agent.py --disable-warnings --tb=short
# 23 passed in 15.73s，exit 0（耗时因机器而异）
.\.venv\Scripts\python.exe -B -m pytest -q -s app/tests/test_review_targets.py::test_real_chat_and_dag_share_verified_evidence
# 该用例打印：modified requested=42 actual=pr-42 run=77 head=v2 match=True
```

这些测试执行了真实数据库、工具路由、规划以及本地审批条件领取；GitHub、模型均不联机。它们验证目标、来源、版本、行为及拒绝原因，不衡量真实模型主观写作质量。
