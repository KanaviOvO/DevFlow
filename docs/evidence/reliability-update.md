# 可靠性补丁：从外部回执到最终证据

## 行为边界

- **草稿**：创建 API、Chat 安全工具与工作流预览共用动作/目标契约。模糊写回或未实现关闭 PR 不生成草稿。外部写入前检查目标和有效凭证；只有可信 GitHub 拒绝回执的明确白名单可标记 failed。未知外部结果标记 needs_reconciliation，不能重复 confirm。仍非远端恰好一次：在外呼后崩溃、本地只记录 executing 时也应人工对账。
- **GitHub CI**：按原始 status 再解释 conclusion，不把一次 run 当整套 required checks。明确同 head、同 attempt 时，刷新失败保留旧 jobs 或日志并分别记录刷新状态；成功空值覆盖，新身份不复用旧明细。Fork 或缺少显式关联的记录仍可能产生证据缺口。
- **日志下载**：自动跟随 GET 重定向，检查最终字节和 MIME。ZIP 按 magic 识别并用归档解析器读取；破损 ZIP 不降级为纯文本。非 ZIP 只有明确 text/plain、合法 UTF-8 且不含 HTML 文档标记才收录；未知类型和错误页不成为 CI 证据。
- **计划与 RAG**：计划编号以结构化参数透传、仍拒绝文本冲突及快照变化。RAG 优先选取完整关系支持句，在 top-k/预算内形成候选文本；门禁和最终 prompt 共享这些片段，不再独立裁剪。仍是有限规则，不承诺覆盖任意自然语言。真正模型和真实向量质量未在本轮实测。
- **MCP**：HTTP Chat 通过应用生命周期惰性启动、共享串行 stdio 客户端。超时、EOF 或响应异常不重放正在执行的请求，下次重建。非 HTTP 调用默认仍是一调用一进程；基准正好以它为对照。不同应用生命周期不共享锁或进程；shutdown 关闭自有进程。单进程串行有排队上限，不能据本机小样本推断生产吞吐。

## 复跑（项目根目录，PowerShell）

```powershell
$py = (Resolve-Path .\backend\.venv\Scripts\python.exe).Path
& $py -B scripts/test_offline.py
& $py -B scripts/offline_chain.py
& $py -B scripts/eval_frozen.py --out .data/reliability-frozen.json
& $py -B scripts/bench_mcp.py --calls 8 --concurrency 2
```

上述测试使用模拟 GitHub、临时 SQLite、真实本地 stdio 进程。没有付费模型调用或真实 GitHub 写入。评测脚本需要 PATH 中有 Git 且提交对象完整；无 Git 的故障提示与上游对象缺失提示分开。旧课程收据保留原样，不混同新的性能或回归证据。


## 收尾回归

- 检索证据窗口保留真实换行；同一文档中的正反陈述保持为两个句子，门禁判定 conflict，回答生成器不运行。
- 独立 PR 评审、Chat/DAG、仓库概况、周报和日志证据索引使用同一个 run 级异常结束策略。原始 status/conclusion 保留；任务/步骤的原始 failure 明细和冻结评测的历史固定评分规则不替换。
- 创建草稿的审计目标使用服务端实际绑定的仓库实体；原始请求仍保留在 request_json。
- Git 不可用时明确退出、不尝试 fetch。FastAPI 的初始化和关闭迁移到 lifespan，退出时等待后台同步取消并关闭本应用 MCP 会话。
