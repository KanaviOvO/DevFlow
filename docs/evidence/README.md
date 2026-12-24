# 可核对、可复跑的交付证据

1. [实验卡：故障、指标和局限](p2-baseline.md) → [冻结的 30 题、来源与 gold](frozen_cases.json) → [同输入逐题双列结果](offline_results.json)。这不是线上 benchmark。
2. [同一次运行的端到端回执](offline-chain.json)。本次报告 ID、会话 ID、草稿 ID 和审计 ID 关联的是同一轮操作，而不是将几个孤立测试拼在一起。PR/CI/Issue 数据在 GitHub 适配器边界模拟；FastAPI、同步落库、编排/重规划、报告、草稿和审批是真实本地代码。任务检索成功但结果为零，不计作支持证据。
3. 用项目 Python 运行 scripts/test_offline.py 验证整个后端；scripts/smoke_api.py 启临时回环监听并关闭。脚本都无需在线模型密钥。
4. [报价及自行联调](../MANUAL_CLOUD.md)：真实质量、费用、延迟需手动补测。 [六课/盲问题库](../bootcamp/README.md)。
