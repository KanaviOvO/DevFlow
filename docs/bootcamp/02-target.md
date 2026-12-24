# 第 2 课｜为什么使用了正确的工具，却分析了别人的 PR？

**80 分钟**：15 分钟反例，20 分钟基线，25 分钟改后源码和回归，20 分钟口述。学完能把“模型幻觉”分解成可定位的数据错误。

## 预测：不要先看回答
仓库里同时有 PR #42 与创建得更晚的 #43。用户点名 #42。模型请求名为 PR 审查的工具；最终文本很像专家写的。现在只知道工具名，能判断它查对了吗？**不能。** 工具名确定动作类别，不确定数据库最终选中了哪一行。先把预期写成“实际取证对象的号码是 42”；不要写成“回答中提到 42”。

```text
#42 → ChatAgent 的工具请求 → 普通 Chat 工具 / 已确认 DAG 中的任务
                                     ↓
                          一个有仓库范围的目标选择
                                     ↓
                       实际 PR、提交、CI 运行及缺口
```
某项目同一个 PR push 新提交，数据库仍可能留有旧版测试。仅按分支名相等也不够，分支名不唯一标识内容。CI 有时测试 PR head，有时测试合并提交；若无元数据证明二者关系，承认“不知道”比猜更可靠。

## 基线实验：重现，不修提示词
仓库根执行：
```powershell
py -3 -B scripts/repro_p1_baseline.py
```
[固定提交复现脚本](../../scripts/repro_p1_baseline.py) 取旧版本的工具闭包做隔离重现。观察 requested 与 actual；检查旧版的排序/选择发生在哪一行。它不是线上 GitHub，也不代表所有上游路径都搞错：上游工作流本就有一部分显式目标保护。错例和路径要成对记录。

## 源码走读：找出四种身份
从 [目标解析器](../../backend/app/services/review_targets.py) 和 [聊天工作流](../../backend/app/api/routes/chat.py) 出发，分别追踪“用户点名”“用户问最近”“显式号不存在”“CI 关联未知”。SQLAlchemy 的对象 id、对外 PR 编号、Git 提交和 GitHub 的 CI run 编号不是一个概念。同步层负责把来源字段带回来，解析层负责判断可用性；即使源库保存一个缺 SHA 的历史行，也不应给它捏造提交值。
在调用链最外面，模型决定后续动作的原始两行如下（[ChatAgent](../../backend/app/services/agents/chat_agent.py)）：
```python
def _route_after_model_decision(self, state: ConversationState) -> str:
    return "tools" if state.get("pending_tool_calls") else "end"
```
这里仅决定“还有工具要调吗”。身份校验不在这两行，不能靠 LangGraph 自动完成。改造段落与完整命令见本课末尾的实证索引。

## 动手预测再验证
```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m pytest -q app/tests/test_review_targets.py
Pop-Location
```
用 [回归测试](../../backend/app/tests/test_review_targets.py) 逐一对照：①查 #42 却遇到 #43 更新；②两个仓库都叫 #42；③目标提交更新，但失败 CI 仍属于旧提交；④找不到指定目标。遇到失败优先打印 repo、PR 号、目标 SHA、run ID、被测试 SHA 与关联依据，不要先让模型改写结论。

## 复盘与口述
面试官问：“为什么不写一句‘只看当前版本’？”应答：“因为在模型拿到材料前，错误的 SQL 记录可能已经选定；模型无法从错误数据恢复丢失的身份。先限制工具数据，再让模型解释。”追问：“没查到是否说明没失败？”应答：“没有可证的当前 CI 是未知，不代表通过。”本课交卷：拿一个错例，用工具输入、实际证据 ID、目标关系三项还原错误；说清哪些是新增，哪些是上游已有。

### 改后源码与实证索引：把风险陈述落在一个布尔条件上
从 [目标解析器](../../backend/app/services/review_targets.py) 的 `verified_for` 读这一段：
```python
head, tested = getattr(pr, "head_sha", None), getattr(run, "head_sha", None)
if not head or not tested or tested not in (head, getattr(pr, "merge_sha", None)):
    return False
```
前面先检查同一 repo，后面还核对运行所记录的关联 PR 号及其 head；所以“tested 与某个 sha 相同”单独不是全部条件。纸上演算：PR42 的 head=A、merge=M，实测 SHA 为 M，且运行声明关联 #42/head=A，能通过这一层；把关联改为 #43，哪怕 M 不变也不可作证。真实元数据不完整时选择保守缺口，不承诺覆盖全部第三方 CI 形态。再确认 Chat 和工作流入口都调用了共用解析器，而不是只修了单测。
[冻结集逐题记录](../evidence/offline_results.json)筛选 target 行：旧 3/10，新 10/10；这里评的是 PR/run 身份，不是报告文风或线上用户满意度。
