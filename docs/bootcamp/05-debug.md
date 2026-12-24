# 第 5 课｜从一份错误报告追责，以及哪些动作必须人工确认

**75 分钟**：10 分钟症状，20 分钟走读记录，25 分钟离线验收，20 分钟口头复盘。全程不向真实 GitHub 写评论。

## 症状与预测
“用户问 #42，报告引用 #43，工作流却显示成功。”成功表示 Python 完成了这一步，不表示选对目标或结论真实。从最早违背预期的环节定位，而不要从模型最后一句话倒着编原因。
```text
请求 repo / 目标 → 工具参数 → 实际证据 ID、提交 → 运行/任务记录 → 回答
                   ↑              ↑                    ↑
                选错参数？     查询错对象？          引用对但解释错？
```
错误分类：缺候选查检索；候选有却未放行查门禁；模型根本没执行查任务状态和依赖；证据正确但主张不成立查对应引用原文。记录不足时，冻结输入另跑一次并标注“复现”；它不等于找回历史运行未保存的内容。

## 走读：报告里保留的究竟是哪一层状态？
在 [chat 路由](../../backend/app/api/routes/chat.py) 找 `_persist_engineering_workflow`、`_conversation_sse`；区分会话、Agent run、工作流 run 和单节点结果。确认计划与对外发布草稿是不同权限/动作。SSE 是一种传输，看到事件只说明服务发送了记录，不保证所有后端操作都实时、永久、按实际完成顺序保存。

在 [草稿 API](../../backend/app/api/routes/action_drafts.py) 看 Python 版的两个非相邻片段：
```python
if draft.status != "pending_confirmation":
    raise HTTPException(status_code=400, detail="只有待确认草稿可以执行")
```
```python
result = await _execute_github_draft(db, draft, repo)
draft.status = "executed"
```
模型提议正文不是授权。Python 把执行放在 confirm 接口内，不过上面的两段之间还有一个决定性的步骤。打开 [PR 草稿绑定与领取](../../backend/app/services/pr_draft_binding.py) 的 `bind_new_pr_comment` 和 `claim_pending`：创建时服务端查自己数据库里的 PR，固化 `review_head_sha`；若草稿附工作流 ID，还要核验该报告评审的仓库、PR、head，不能任由调用方改目标。

假设第一个人审 V2 时生成草稿，第二个人已同步 V3。确认对 PR 评论做的是一次带条件的数据库更新：必须仍处于 pending、属于同仓同目标，并且数据库中该 PR 的当前 head 等于草稿保存的 head。旧草稿或缺少绑定的遗留稿会被标记 stale，返回 409，外发次数为 0；需要对新版本重新评审，而不是把 V2 的意见改个版本号重发。

若两个确认同时到，数据库只让一个更新生效。关键是**先提交领取，再执行外部写入**：
```python
claimed = db.execute(stmt.values(status="executing").execution_options(synchronize_session=False)).rowcount
```
外部正在写时，第二个会话已经看见它不是 pending。[竞争与过期用例](../../backend/app/tests/test_pr_draft_binding.py) 用两个会话阻塞第一个发送，再尝试第二次确认。自己画状态：pending → executing → executed；过期的 pending → stale。这仍不是远端恰好一次：本地尚未同步的 GitHub 推送不会神奇地出现在 SQL 检查里；若外部已写而进程崩溃，本地可能停在 executing。先查审计和远端状态，人工对账，不盲目重发。已知发送前失败记为 failed_precheck；有可信拒绝回执才记为 failed；读超时、未知回包等记为 needs_reconciliation，不再次接受同一份草稿的 confirm。

## 实验：安全地验证一次闭环
从 [草稿测试](../../backend/app/tests/test_expansion_features.py) 找 `test_send_report_action_draft_confirm_records_execution`。它验证的是内部报告的执行记录，不是远端评论送达。根目录运行：
```powershell
Push-Location backend
.\.venv\Scripts\python.exe -m pytest -q app/tests/test_expansion_features.py -k send_report_action_draft_confirm_records_execution
Pop-Location
```
再看本项目的闭环验收（见课程首页“实证索引”）：对照请求目标、workflow_run_id、任务结果、草稿的目标与审计结果是否属于同一条业务链。测试替身必须替换实际外部发布调用；不要求你拿真实令牌“证明能发”。若无结构化外键，指出是靠哪条 trace / metadata / 目标关系串起，而不要说所有记录共用同一主键。

## 复盘与口述
用固定模板做一分钟故障汇报：“预期对象是什么 → 第一个错误出现在什么边界 → 哪条证据排除了其他解释 → 哪个回归可以防止再次出现 → 哪种失败还没解决”。附加追问：单实例本地演示与多人部署，在鉴权、并发写与审计留存上有什么不同？这是设计讨论，不代表已经实现多租户和全链路追踪。

### 同次 HTTP 验收拆解
在 [同次闭环脚本](../../scripts/offline_chain.py) 中找以下断言（它们是要检验的条件，不是理论图）：
```python
assert draft["status"]=="pending_confirmation" and sent.await_count==0
```
服务真的保存了草稿；替身的外呼计数为零。一次 confirm 后核对目标 #42、审计 ID，再次顺序 confirm 应冲突且替身计数不变。收据由脚本把 workflow_run_id、conversation_id、PR 与 head 写进草稿 metadata，再与取回的记录对照；这是可回放关联，不是“任何来源的草稿默认存在该数据库外键”。远端发送器被替换了，不能声称已向真实仓库发过评论。读[收据](../evidence/offline-chain.json)时试着解释这一组看似冲突的值：`metrics.success_count=5`、`metrics.execution_rounds=2`、`metrics.replan_count=1`，但 PR 仍建议“暂缓”。因为 5 个节点成功**完成评审工作**，不等于 CI 通过。此次 `mock_post_calls=1`、`external_posts=0`、第二次确认 HTTP 400；这是重复请求的测试，不是向 GitHub 发了一次评论或远程比较了 head。
