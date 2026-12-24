# 4. 协作编排与补查｜评分参考

[全题册](questions.md) · [评分规则](mock-interviews.md)

### Q25　为什么不让一个 Agent 做完所有事？

- **目的：**看是否有成本与边界意识。
- **合格回答：**多角色隔离证据、并行读取和可定位的缺口适合复杂任务；简单单事实问题单 Agent 或规则更便宜。收益需用同条件对照验证。
- **核查证据：**[agents/workflow_orchestrator.py](../../backend/app/services/agents/workflow_orchestrator.py)
- **答对后深挖：**怎样设计不偏向多 Agent 的基线？
- **答偏时追问：**不要报角色数量，说出哪种输入不需拆图。

### Q26　所谓的两个“图”到底是哪两个？

- **目的：**区分控制循环与领域任务依赖。
- **合格回答：**外层 LangGraph 控制模型决策、调用工具、回到决策或停止；内层工程工作流是被调用的能力，调度任务依赖、观察和综合。
- **核查证据：**[agents/chat_agent.py](../../backend/app/services/agents/chat_agent.py)
- **答对后深挖：**循环为什么不违背内层 DAG 无环？
- **答偏时追问：**请分别举一条外层边与内层依赖边。

### Q27　Planner 输出了 JSON，为什么不立即全并发执行？

- **目的：**确认结构化合法不等于可调度。
- **合格回答：**需要核对角色、依赖与任务身份，只有依赖成功的节点可就绪。合法 JSON 仍可能有环、缺失依赖或超出允许范围。
- **核查证据：**[agents/workflow_orchestrator.py](../../backend/app/services/agents/workflow_orchestrator.py)
- **答对后深挖：**缺失依赖和任务执行超时报错属于同一层吗？
- **答偏时追问：**如果 A 等 B、B 等 A，ready 集合会怎样？

### Q28　下游 skipped 是不是它自己失败了？

- **目的：**检查失败传播。
- **合格回答：**上游失败或被跳过使下游不满足执行前置条件，记录 failed_dependencies。独立分支仍可继续；不要把下游当作起因。
- **核查证据：**[tests/test_workflow_orchestrator.py](../../backend/app/tests/test_workflow_orchestrator.py)
- **答对后深挖：**怎样找第一条原始错误？
- **答偏时追问：**看到了哪些字段证明下游没有执行？

### Q29　并发是怎样实现的，为什么吞吐不一定翻倍？

- **目的：**Python async 与批次调度。
- **合格回答：**就绪列表切片控制并发，asyncio.gather 等待本批。IO 能重叠但外部限流、慢任务和批次屏障限制收益；是否变快要看实际耗时。
- **核查证据：**[agents/workflow_orchestrator.py](../../backend/app/services/agents/workflow_orchestrator.py)
- **答对后深挖：**如果本批只有一个慢任务，下批依赖何时检查？
- **答偏时追问：**给出最大并发与总耗时并非线性关系的场景。

### Q30　Observer 为什么需要证据缺口而不是“我想再想想”？

- **目的：**控制二轮价值与停止条件。
- **合格回答：**观察失败、缺证据或低置信等可处理问题，再在限制内规划；无缺口直接综合，预算耗尽保留未知。确认的计划也可禁再规划。
- **核查证据：**[tests/test_workflow_orchestrator.py](../../backend/app/tests/test_workflow_orchestrator.py)
- **答对后深挖：**花费变高但没有新证据该怎样记录？
- **答偏时追问：**同样的图再次生成是否意味着有实质进展？

### Q31　首轮任务成功，二轮还需要把它再执行一遍吗？

- **目的：**辨认缓存/复用与错误复用。
- **合格回答：**编排器将 previous_results 中成功任务纳入 completed，已完成 ID 可从待执行任务移除；但复用必须与同一目标、版本和语义一致。
- **核查证据：**[agents/workflow_orchestrator.py](../../backend/app/services/agents/workflow_orchestrator.py)
- **答对后深挖：**任务名一样但目标换了能继续复用吗？
- **答偏时追问：**哪种状态不应算成功的上游？

### Q32　总结 Agent 的一句“可以合并”是否最终授权？

- **目的：**分离工程判断与执行权限。
- **合格回答：**它是依据输入生成的综合建议。观察结果、缺口和审批约束仍需可核查，没有证据不能声称工程师已批准或远端已执行。
- **核查证据：**[agents/observer_agent.py](../../backend/app/services/agents/observer_agent.py)
- **答对后深挖：**总结与某个角色说法冲突，应看谁的原始证据？
- **答偏时追问：**哪条调用实际向外部执行，而不是汇总文字？
