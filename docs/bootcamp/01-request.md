# 第 1 课｜从一句“能合并吗”到一条可追踪请求

**75 分钟**：15 分钟背景与预测，20 分钟手绘与源码，25 分钟请求实验，15 分钟复盘。课前仅需会读函数调用。你不用装前端、先学 LangGraph 或购买 GPU。本课暂时不用真实 Key。

## 背景与预测
评审员问“订单仓库 PR #42 退款舍入改动可以合并吗？”这句话包含三类工作：定位哪份改动；查它对应的检查及团队规范；把事实整理成风险和下一步。同步库里即使真的有一个红灯，也不一定属于这次改动。先预测：如果只有自然语言“#42”，能唯一确定目标吗？不能，两个仓库可有相同 PR 号。一份 PR 也可能先后有两个提交；PR 编号回答“哪件事”，提交标识回答“哪一版”。

## 画一遍数据流
```text
PowerShell / HTTP → FastAPI → 取仓库和会话 → 组装历史、证据、工具
                                         ↓
       PostgreSQL 或 SQLite ← 审计/会话 ← ChatAgent → 工具读取资料
```
PR 是提议合入的改动；CI 是针对某个运行和提交的检查。CI 的失败结论是事实；“舍入算法一定写错”则是推测。收到 HTTP 200 是接口成功，不是发布通过。数据库保存同步时看到的状态，不等于每次问答都刷新 GitHub。

## 只读三行源码
在 [聊天路由](../../backend/app/api/routes/chat.py) 找 `_conversation_response`，分开看下面两处：
```python
repo = _repo_or_404(db, payload.repo_id)
conversation = ensure_conversation(db, repo.id, payload.conversation_id)
```
这里 repo_id 是本系统的仓库标识，并非 PR 编号。服务器先选仓库，再在该仓库下确定会话。
```python
context["tools"] = _build_conversation_tools(repo, conversation, db, mcp_client=mcp_client)
result = await ChatAgent().run({"message": payload.message}, context)
```
注意模型拿到的是后端装配的工具，而不是数据库连接。`await` 表示等待这次异步操作，不是自动把任务拆给多个 Agent。API 请求格式看 [ChatRequest](../../backend/app/schemas/chat.py)。

## 本课实验：从零发第一条请求
在仓库根的 PowerShell，用项目 [启动说明](../../README.md) 创建虚拟环境并启动纯 API 演示。启动后：
```powershell
$u = 'http://127.0.0.1:8000'
Invoke-RestMethod "$u/health"
$r = (Invoke-RestMethod "$u/api/repos") | ForEach-Object { $_ } | Where-Object full_name -eq 'course-demo/devflow-sample-api' | Select-Object -First 1
$body = @{repo_id=$r.id; message='分析 PR #8 的证据'} | ConvertTo-Json
Invoke-RestMethod "$u/api/chat" -Method Post -ContentType 'application/json; charset=utf-8' -Body ([Text.Encoding]::UTF8.GetBytes($body))
```
先看健康，再看 repo_id，再看聊天结果。这里是种子 PR #8，不是后面反例的 #42。若没有 Python 依赖，读 [离线种子](../../scripts/seed_demo_data.py) 并沿路由手工走一遍；不要把手工走读写成服务验收。默认脚本是离线演示；页面或接口有回答，不代表 DeepSeek 已经被调用。

## 复盘与口述
- 如果仓库取不到，应该先查输入与同步，不是加长 prompt。
- 如果有人问“你是不是造了自动合并机器人？”请区分**输出建议、提出草稿、获得人工确认、执行外部写入**。不要把动作意图说成执行事实。
- 90 秒口述：先说用户为什么要在四处查材料；再说后端如何固定范围；最后用“工具读证据、模型给建议、外部动作需审批”收尾。交卷标准：不背任何框架名也能讲明白。
