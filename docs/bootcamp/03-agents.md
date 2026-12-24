# 第 3 课｜两个“图”：一个决定要不要查，一个决定让谁查

**80 分钟**：10 分钟画边界，25 分钟读调度，25 分钟运行三种故障，20 分钟追问。不要用“几个模型同时聊天”解释多 Agent。

## 背景与预测
查单个 PR 的标题，用一条数据库查询即可。若要判断能否合并，却可能同时需要改动分析、阻塞 Issue 和 CI，再补一份结算规范。一个模型有可能做完，但混在一轮长上下文里难以单独检查谁拿了哪些证据。预测：PR 分析失败后，依赖 PR 的节点应怎样？独立的 CI 呢？

```text
外层模型决策 ⇄ 工具执行 ——选中 workflow.run_engineering_review——┐
                   首轮已就绪任务并发 → Observer → 有缺口且有预算？
                                         ├─ 否 → Synthesis
                                         └─ 是 → 有限重规划 → 汇总
```

## 真代码：并发不是不分先后
在 [工作流编排器](../../backend/app/services/agents/workflow_orchestrator.py) 找 `_run_task_graph`：
```python
ready = [
    task
    for task in pending.values()
    if all(dependency in completed for dependency in task.dependencies)
]
```
读成：“某个任务的**全部依赖成功**，才进入这一批。”失败依赖另外进入 blocked_dependencies；只要有一个失败/被跳过，下游得到 skipped 和原因。两个并发任务的完成先后不构成依赖。
```python
batch = ready[: spec.max_parallel_tasks]
batch_results = await asyncio.gather(
    *(self._run_single_task(task, spec, context) for task in batch),
    return_exceptions=False,
)
```
`[:n]` 是限制一批长度，`gather` 等本批；这不是“一个节点一完成，就立即把其下游送入另一个执行池”。成功历史可跨轮复用。观察、是否值得重规划、规划的新图、最后综合是四件事。确认计划时还可禁用再规划，不要说“每次至少两轮”。

## Skill 和 MCP 放在哪一层？
[Skill 注册表](../../backend/app/services/skills/registry.py) 装载角色规则、受控资源并参与工具约束；[MCP 客户端](../../backend/app/services/mcp_client.py) 用子进程/JSON-RPC 调工具。前者不是远程连接，后者也不是专业判断标准。普通 HTTP Chat 在应用生命周期内串行复用一个 stdio 子进程：第一次 start → initialize → initialized，后续按请求 ID 执行 tools/call；服务关闭才清理，协议失败或超时则废弃旧会话、下次重建。评测等非 HTTP 路径默认仍逐次启动。inspect_server 才主动请求 tools/list。不要套用 Go 版 Host 的每个细节。

## 实验：只改故障，不猜输出
```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m pytest -q app/tests/test_workflow_orchestrator.py -k "runs_ready_tasks or replans_with_rag or marks_dependents_skipped or times_out_stuck"
Pop-Location
```
读[用例](../../backend/app/tests/test_workflow_orchestrator.py)的 fake runner：写下每个节点何时 runnable、依赖失败后的实际状态、超时错误以及 replanner 的理由。fixture 的目的不是证明模型规划得好，而是当规划固定时，验证 Python 真正执行了图。将该图与仍需人工运行的单 Agent/多 Agent 对照分开陈述。

## 复盘与口述
十秒钟区分两个图：“外层选工具，内层调度一份有依赖的工程计划。”再用 90 秒补充失败传播、最大并发、重规划上限和成本；最后举反例：只查最新一条记录时，不值得跑完整协作图。若不知道哪个环节耗时最大，先找 run/task 耗时与模型调用数，不靠直觉承诺并行必然变快。
