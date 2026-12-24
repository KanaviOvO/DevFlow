# DevFlow Python：证据驱动的六课面试冲刺

**使用对象**：第一次系统学习 PR、CI 和 Agent、准备 Agent 开发或 Agent 应用后端岗位的人。默认通过聊天教学，不需要 JavaScript；运行示例使用 PowerShell。不是 60 道语法题，也不是拿上游 README 背关键词。

## 先按因果顺序学
| 课次 | 业务问题 | 课堂交付与通过标准 |
|---|---|---|
|[1　请求与范围](01-request.md)|哪一个用户、哪个仓库、哪次提交？|90 秒画出请求与证据路径，能区分服务成功和评审成功。|
|[2　目标绑定](02-target.md)|为何问 #42 却查到 #43？|现场复现旧版、解释统一目标解析与缺口；不用提示词掩盖选错数据。|
|[3　多 Agent](03-agents.md)|何时拆图、何时该停？|手推并发、失败跳过、超时和有限补查，说出不值得用多 Agent 的例子。|
|[4　检索与拒答](04-evidence.md)|真引用怎么仍推不出答案？|给出相关词齐全却拒答的反例，以及合法跨文档可答的正例。|
|[5　事故与审批](05-debug.md)|报告哪一步先出错？外部动作是谁确认的？|对齐目标、工作流与草稿，区分顺序重放、双会话原子领取、本地版本过期与远端恰好一次。|
|[6　实验与答辩](06-experiments.md)|是否真比基线更好、值不值？|用原始分子/分母讲结果，区分离线契约、真实模型与未验证部分。|

**冲刺排期**：3 天 × 2 课，或 6 天 × 1 课。每天开课先讲现象，请学员预测；每 15–20 分钟回到一条源代码或证据。如果答不上，优先画两条具体数据，不反复考语法。课程完成不代表掌握：完成两场 [盲问面试](mock-interviews.md) 并按量表记录缺口后，再回到对应课次。

## 实证索引（命令在仓库根目录执行）
- **起点**：[上游固定提交复现](../../scripts/repro_p1_baseline.py)。`py -3 -B scripts/repro_p1_baseline.py`，比较 requested=42 与 actual=pr-43。演示的是普通 Chat 的旧目标选择，不是所有工作流都忽略显式目标。
- **改后源码**：[P1 统一解析](../../backend/app/services/review_targets.py) → [Chat 与 DAG 接线](../../backend/app/api/routes/chat.py)；[P2 门禁入口](../../backend/app/services/rag/answer_gate.py) → [关联证据支持](../../backend/app/services/rag/relation_support.py) → [答案生成](../../backend/app/services/rag/qa.py)。
- **离线评分**：`py -3 -B scripts/eval_frozen.py`。见[冻结试卷](../evidence/frozen_cases.json)、[逐题结果](../evidence/offline_results.json)。每组 6 开发 + 4 最终。样本是构造并冻结的证据契约，不是真实用户流量。此命令会重写默认报告；要保留原件可指定 `--out` 到自己的文件。
- **同次 HTTP 链**：在有依赖的环境运行 `.\backend\.venv\Scripts\python.exe scripts/offline_chain.py`。看[执行脚本](../../scripts/offline_chain.py)与[验收收据](../evidence/offline-chain.json)。看报告、草稿 metadata、确认后的状态和审计，而不是用不同运行的 ID 拼接故事。不向真实 GitHub 发评论。
- **人工报价**：`py -3 -B scripts/manual_compare.py` 默认只报价。真实 API 与向量检索仅依照[操作与预算手册](../MANUAL_CLOUD.md)由操作者确认后手动运行，不能引用尚不存在的成绩。
- **口试材料**：[无答案题册](questions.md) → [两条递进面试路线](mock-interviews.md) → [分册参考](answers.md) → [项目陈述和简历模板](resume.md)。

## 已知结果该怎样讲
基线与改后在同一小型冻结集中：指定目标类 **3/10 → 10/10**；RAG 决策与接纳 ID 集合 **3/10 → 10/10**，其中错放行为 **6/6 → 0/6**，误拒为 **0/4 → 0/4**；综合输入证据经同一条离线评分策略，**4/10 → 10/10**。在 RAG 正例中可答 4 道，但旧版有 1 道虽然允许回答却夹带了不应采用的证据，因此 RAG 的总分不是 4/10。**并未测量真实模型、多 Agent 相对单 Agent 的质量增益或线上准确率。** 分数、语义边界与样本哈希以逐题 JSON 为准。

## 在聊天里如何开始
直接说“第 1 课，从用户问题讲起”，或“开始模拟 A，只读我的简历，不给答案”。面试结束后再开答案。若想压缩时间，优先做第 2、4、6 课，但不要跳过第一课的身份图。
