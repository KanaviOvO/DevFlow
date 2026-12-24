# 第 4 课｜RAG、记忆与拒答：两条真引用为何也可能是一个假结论？

**85 分钟**：15 分钟资料分流，20 分钟逐行读门禁，30 分钟四组实验，20 分钟诊断与复述。

## 先猜后判
问“ERR_421 会影响 v2.1 吗？”排障手册提到错误码，另一份无关联发布说明提到版本号。单词都搜得到，足够吗？不能把“有这种错”与“发过这一版”相乘，推出两者有关。反方向也要思考：运行日志写着“Run #880 复现了 ERR_421”，另一份构建记录写着“Run #880 测试了 v2.1”。两条事实有共同的运行编号；排斥所有跨文档证据又会漏掉可答问题。**同源只是线索，不是语义蕴含证明。**

```text
问题 → 选来源 → 召回候选 → 融合/可选重排 → 回答门禁 ┬─ 缺材料/冲突 → 不生成
                                                       └─ 允许 → 生成并附来源
```
当前 PR 状态优先查结构化记录；当前代码查对应工作区；制度和历史故障说明适合语义检索。Embedding 负责找“表达不同但意思相近”，关键词分支找精确标识符；RRF 融合排序，不把异构分数当同一种概率，重排也不能让库里不存在的证据凭空出现。离线演示的确定性向量不是经过训练的语义模型。

## 核心两行：门禁和模型不在同一步
在 [问答服务](../../backend/app/services/rag/qa.py) 找 `answer_question`：
```python
if not sources or decision != "answer":
    return {
```
提前返回的意义是**不调用生成模型**，不是先生成再藏起来。重点读返回的 decision、sources 与 generation_mode。门禁放行后若没有可用模型也可能走抽取回答，所以看到文字并不能证明已外呼 DeepSeek。
```python
if settings.rag_llm_enabled and settings.llm_api_key:
    answer = await (llm or LLMClient()).chat_text(RAG_SYSTEM_PROMPT, _context_message(question, sources))
```
再到 [关系门禁](../../backend/app/services/rag/answer_gate.py) 的 `evaluate_answer_gate`，对比新旧对版本、错误码、作用范围的要求。冲突时记录矛盾来源，与“没有这个主题”的拒答分开。留意：只要一个规则是启发式，就应报告边界，不能许诺可以辨认所有自然语言事实。

## 实验：保持问题相同，只替换证据
|证据组合|先预测|若结果相反，定位哪里|
|---|---|---|
|仅有错误码，没有目标版本|证据不足|哪些限定词被当作必需？|
|两个文档各提一个词且互不关联|不应拼接|哪个关系键把它们错误连接？|
|可核查的记录直接说明该版本有该错误|应允许，而不只是因词共现|提取到了什么关系与来源？|
|错误观测和被测版本明确指向同一运行编号|应允许这种合法组合|是否在降误放时引入误拒？|

用 [冻结集](../evidence/frozen_cases.json) 的 rag 组和 [RAG 问答用例](../../backend/app/tests/test_rag_qa.py) 检验。运行：
```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m pytest -q app/tests/test_rag_qa.py -k "does_not_call_llm or offline_extractive"
Pop-Location
```
读 pytest 中设置的假模型和断言；查 [离线逐题结果](../evidence/offline_results.json) 对照实际 decision。不要把固定用例答对直接换算成真实模型的事实正确率。

## 记忆：过期事实不因被“记住”而变新
[会话记忆](../../backend/app/services/chat_memory.py) 和 [上下文预算](../../backend/app/services/context_compression.py) 负责保留有限历史；一条历史回复说“CI 绿了”，只能解释当时在聊什么，不能替代当前提交的 CI。测试时让用户在下一轮问“那现在呢？”；预测应用应重新定位相关提交，而非把上一轮断言抄进报告。

## 复盘与口述
用三句不同的话解释“Recall@K 很高”“引用存在”“原文直接支持主张”，每句配一个会失败的反例。听到“提高了知识准确率”要追问：是召回、错放行、误拒还是引用支持？指标不能互换。

### 改后源码与五道有用的标记题
[关系证明器](../../backend/app/services/rag/relation_support.py) 把错误观测和构建版本按运行编号分组，最后做这个交集：
```python
joins = sorted(observations.keys() & builds.keys())
```
纸上填两张表：第一张“哪次运行观察到 ERR_421”，第二张“哪次构建验证的是 v2.1”。若没有交集，不能只因为两张表分别非空就回答；如果确有直接范围陈述，程序也允许走单记录分支。能回答“明确不受影响”并不是拒答；相互冲突的正反直接陈述要有不同 decision。
[冻结题目](../evidence/frozen_cases.json)中 rag-02 是无关来源，rag-03 是同文档仅共现，rag-04 是直接支持加噪声，rag-05 用共同 run 关联，rag-09 是明确否定。把它们收到的 `accepted_evidence_ids` 与 gold 逐项对照，再看 [关系测试](../../backend/app/tests/test_relation_gate.py)。本实现只覆盖规定的错误标识、版本和支持关系，不把自由文本中的任意因果关系都自动判为真。
