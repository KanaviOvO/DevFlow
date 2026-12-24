# DevFlow · AI 辅助代码评审工作台

**“PR #8 能不能合并？依据是什么？”** DevFlow 把 PR、Issue 和 CI 记录放在同一个评审流程里：先核对目标和任务，再由人确认执行，最后查看引用与工具调用。也可以只导入 Git 文件清单，逐项记录上线前还需核对的变更。

[本地运行](#本地运行) · [三个演示](#三个演示) · [工程设计](#工程设计) · [评测结果](#评测结果) · [回归测试](#回归测试)

![DevFlow 离线工作台：演示仓库、智能对话和评审入口](docs/images/devflow.png)

**技术栈**：Python / FastAPI / SQLAlchemy · React / TypeScript / Vite · SSE 流式响应。后端基于 [xiaocqaq/DevFlow](https://github.com/xiaocqaq/DevFlow) 的 `a09a009` 版本。此版本重点扩展了评审目标校验、证据约束、前端工作台、本地变更复核和代码审查评测。

## 本地运行

在仓库根目录打开 **Windows PowerShell**，确保 `python` 指向 **Python 3.12**。首次安装需联网，前端已构建。以下演示无需 Node.js、Docker、GitHub 令牌或模型密钥。

```powershell
python -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\start.ps1
```

打开 [工作台](http://127.0.0.1:8011/)，左上角应显示 `devflow-sample-api`，右上角显示「离线模式」。也可以查看 [API 文档](http://127.0.0.1:8011/docs)。后续启动只需最后一行。

[启动脚本](scripts/start_api.ps1) 将示例数据写入本机 SQLite，使用确定性向量与预置仓库证据，关闭自动同步和在线模型调用。这里验证的是评审流程，不是在线模型或向量检索的效果。体验完成后运行 `.\stop.ps1`。

## 三个演示

### 1. 从 PR 引用到人工确认

1. 在「智能对话」中新建对话，发送 **分析 PR #8 的改动与合入风险**。展开「引用来源」，核对标题 `Refactor GitHub sync service`。点击「有帮助」后刷新，反馈仍应保留。
2. 点「多智能体评审」，发送 **请审查 PR #8、Issue #1 和 CI，判断能不能合并。**
3. 在[评审计划](docs/images/plan.png)里核对 PR、Issue 和 CI 任务，再点「确认执行」。结果中应出现「工具调用」。确认的是分析计划，不会合并 PR。

### 2. 用一份 Git 快照复核变更

打开 [本地变更复核](http://127.0.0.1:8011/#local-review)，点「导入快照或复核记录」，选择仓库中的 [docs/examples/review-snapshot.json](docs/examples/review-snapshot.json)。这是三条合成文件变更，不需要访问自己的 Git 仓库。

- 应显示 **3 个文件，+99 / −16**。选中「数据变更」，可以看到新增的 `migrations/008_reviews.sql`。
- 写一条回退备注，标为「需跟进」，点「导出复核记录」。刷新后导入刚下载的 JSON，状态和备注应恢复。未导出的修改只留在页面内存中。

<details>
<summary>查看复核界面和快照边界</summary>

![导入示例后，迁移脚本被标记为需跟进，备注保留在复核记录中](docs/images/review-desktop.png)

[导出工具](scripts/export_review.py) 只读取两个本地提交间的相对路径、变更状态、增删行数和版本标识，不导出源码。路径和人工备注仍可能敏感。页面按文件信息生成待办，不判断逻辑正确性；「未伴随测试文件变更」也不等于没有测试。

</details>

### 3. 看一个模型判对问题、但分错类别的例子

进入 [审查评测](http://127.0.0.1:8011/#model-review)，默认显示两条偏差。点 [stock.go](docs/images/model-review.png)：原库存 5，入库 2，预期是 7，新代码却把库存直接覆盖成 2。模型找到了第 33 行，但把「状态」归为「聚合」。点「查看全部样例」可浏览 20 条记录，不会产生新调用。

## 工程设计

| 评审时可能出错的地方 | 处理方式 | 源码入口 |
| --- | --- | --- |
| 点名 PR #42，却分析了更新的 #43 | 在当前仓库解析显式编号；目标有歧义时拒绝猜测，把已选目标带入任务计划。 | [目标绑定](backend/app/services/review_targets.py) · [测试](backend/app/tests/test_review_targets.py) |
| 多个 Agent 的结论不一致 | 规划器声明任务依赖，编排器调度专项分析，观察器检查冲突和缺口，再汇总结果。 | [规划](backend/app/services/agents/planner_agent.py) · [编排](backend/app/services/agents/workflow_orchestrator.py) |
| 检索命中关键词，但原文不支持结论 | 知识问答会检查证据能否支持问题中的关系。例如只提到某个版本和错误码，不等于该版本复现了这个错误。 | [证据校验](backend/app/services/rag/answer_gate.py) · [关系测试](backend/app/tests/test_relation_gate.py) |
| 外部写入超时，是否再发一次？ | 把结果未知的草稿标为 `needs_reconciliation`，阻止再次确认，等待人工核对远端结果。 | [动作审批](backend/app/api/routes/action_drafts.py) · [处理边界](docs/evidence/reliability-update.md) |
| 人工意见被套到另一份提交上 | 导入记录时服务端重算核对项，校验快照摘要与规则版本。摘要用于发现错配，不是身份签名。 | [复核 API](backend/app/api/routes/local_reviews.py) · [界面](frontend/src/LocalReview.tsx) |

## 评测结果

用 10 组正反例分别衡量**能否识别回归**和**能否精确定位**。严格匹配要求正例的类别、变更行号都正确，负例不误报。

| 方法 | 有无回归判断正确 | 严格匹配 | 误报 / 漏报 |
| --- | ---: | ---: | ---: |
| 新增行规则（可离线重跑） | 9 / 20 | 8 / 20 | 6 / 5 |
| DeepSeek V4.1 Flash（历史结果） | 20 / 20 | 18 / 20 | 0 / 0 |

这是一次小规模合成实验。规则只看新增行，模型还看需求与上下文，不能据此推断真实仓库的缺陷检出率。[样例及标注](eval/code_review/cases.json) · [规则结果](eval/code_review/baseline.json) · [模型原始记录](eval/code_review/flash.json) · [计分代码](backend/app/services/llm/review_lab.py)

## 回归测试

在完成安装后的仓库根目录运行。离线测试需要 Git；无需启动工作台。

```powershell
.\backend\.venv\Scripts\python.exe -B scripts/test_offline.py
.\backend\.venv\Scripts\python.exe -B scripts/review_lab.py --split test --out baseline-local.json
```

本次离线回归通过 **326 项**。第二条命令只跑规则，`rule.accuracy` 应为 `0.45`，`rule.exact` 为 `0.4`。`skipped` 表示未调用模型。报告不覆盖已有文件，重跑请换输出文件名。

<details>
<summary>浏览器与前端测试（Node.js 24、pnpm 11、Microsoft Edge）</summary>

保持工作台在 8011 运行，另开 PowerShell，在仓库根目录执行：

```powershell
pnpm install --frozen-lockfile --ignore-scripts
pnpm test
$env:DEVFLOW_PORT = '8011'
pnpm run e2e
pnpm run e2e:review
node tests/model-review.mjs
```

[两项 SSE 测试](tests/sse.test.mjs)覆盖分块和异常断流。三个浏览器脚本分别验证[对话及计划确认](tests/smoke.mjs)、[记录恢复与错配拦截](tests/local-review.mjs)、[偏差筛选及离线浏览](tests/model-review.mjs)，并检查 390 px 窄屏布局。

</details>

<details>
<summary>其他实验记录与上游版本</summary>

另有一组 [30 题证据校验实验](docs/evidence/offline_results.json)，针对目标选择、引用与回答决策，与上面的 20 条代码变更分开计分。[端到端评审记录](docs/evidence/offline-chain.json) 使用模拟 GitHub 数据，不代表线上执行。

上游基准提交为 `a09a009aa31355fb3f1a498ef657a1f01713ab2e`。当前仓库不包含上游完整历史，因此历史版本对照脚本不属于上述快速复现步骤。

</details>
