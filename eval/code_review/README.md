# DevFlow 业务代码审查实验

[实测明细](flash.json) · [规则重放](baseline.json) · [样例与参考标注](cases.json) · [审查与计分逻辑](../../backend/app/services/llm/review_lab.py)

## 已完成的对照

DeepSeek V4.1 Flash，调用模型名 `deepseek-flash`，官方 Chat Completions API，关闭思考、温度 0、JSON 输出、最多 384 输出 tokens。不启用工具，不将输出写回仓库。已发 20 次独立请求，均获得可解析的结果。未使用真实项目代码、个人材料或生产数据。本实验与原有的 30 题证据契约评测、Git 文件元数据复核清单是三个不同任务。

| 方法 | TP / FP / TN / FN | 有无问题判对 | Precision / Recall / F1 | 严格匹配 | 模型调用费 |
|---|---|---:|---|---:|---:|
| 新增行启发式规则 | 5 / 6 / 4 / 5 | 9/20 | 45.45% / 50% / 47.62% | 8/20 | 0 |
| V4.1 Flash | 10 / 0 / 10 / 0 | 20/20 | 100% / 100% / 100% | 18/20 | 高峰价估算 0.0144492 元 |

仅比较是否存在功能回归。严格匹配还要求正例类别与新增行号均正确，负例须不报；不自动评价理由质量。10 个正例中类别与行号均中 8 个。cr-466 把零值回退归为边界而非空值，cr-801 把库存覆盖归为聚合而非状态。两次均定位到标注行且指出了逻辑问题，说明分类边界需复核。保留原标注，未根据结果改分。

- 共 24 个新编短变更（4 开发、20 测试），Python、Go、TypeScript、SQL 各 6 条。测试集是 10 组同需求的正反例，组间不跨分区；并非 20 个独立生产事故。参考答案由构造样例时设定，无独立专家复标。单次评测，不能外推为项目级准确率、安全检测率或防护能力。
- 规则只看新增行是否首次出现敏感写法（例如排序方向、聚合函数、比较符）；模型还能读自然语言约定及上下文。比较的是两条完整策略，不是等信息量的模型消融。模型输入不含答案、规则输出、分区或配对编号。无返回/无效行号不算“检查通过”；不完整批次不计算全量模型指标。
- 输入 6,327 tokens，其中缓存命中 1,280；输出 538。按[官方模型与价格](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)的两档快照，(5047 × 2 + 1280 × 0.04 + 538 × 8) / 1000000 = 0.0144492 元（高峰），空闲价 0.0072246 元。不是账户实际扣费，不含机器成本。重跑前核对价格，模型别名可能更新。
- 下一步优先扩充多文件、多个候选行和业务歧义样本，引入第二标注人并冻结新测试集。若专门投 Agent 安全，应单独评价错误执行、越权写回、证据不足时的误放行和误拒，不用本表代替。

## 看结果，不付费

在改进版 DevFlow 根目录执行：

```powershell
.\start.ps1 -Port 18371
# 打开 http://127.0.0.1:18371/#model-review
# 完成后 .\stop.ps1 -Port 18371
$py = (Resolve-Path '../../devflow-python-api/backend/.venv/Scripts/python.exe').Path
& $py -B scripts/test_offline.py -p no:cacheprovider app/tests/test_review_lab.py
& $py -B scripts/review_lab.py --split test --out my-baseline.json
```

页面只展示随构建打包的合成实验快照，可切换偏差与全量记录；不会调用模型或自动载入新报告。不要把私有报告放进前端。测试会重新计算指标和费用；已有文件不会被覆盖。

## 显式重跑（会产生新费用）

```powershell
& $py -B scripts/review_lab.py --split test --live --budget 1 --env-file ../../devflow-python-api/.env --out my-flash.json
```

脚本固定使用官方 Flash 端点，只从进程变量或指定文件读取 LLM_API_KEY，不修改原工程模型选择。预估按 UTF-8 字节上浮、输出上限和高峰单价留量；这是本地预算预检，不是供应商扣费硬限额。每次至多 20 个请求，不自动重试。接口失败或用量缺失会中止剩余调用；退出码 2 表示报告不完整或输入错误。切勿提交环境文件或真实代码报告。

若要让工作台其他功能也使用 Flash，在副本根目录私有 .env 中设置 LLM_MODEL=deepseek-flash、LLM_BASE_URL=https://api.deepseek.com 和自己的 LLM_API_KEY，再用 `.\start.ps1 -UseConfiguredLLM -Port 18371` 启动。普通启动仍离线。开启在线工作台可能发送仓库上下文，本轮没有开启。

## 审查一个自己的提交

```powershell
& $py -B scripts/review_lab.py --repo D:\path\repo --head HEAD --path src/basket.py --requirement '同价商品也要逐件计入总价' --out preview.json
```

默认只在本机提取最近两个提交的指定单文件 diff、调用规则，不提交模型。不含标签，不计算准确率。确需付费外发时先逐行核对 preview.json 中的路径、业务约定、上下文和 diff，确认允许披露后再用相同参数、不同输出文件名并附加 `--live --env-file <配置文件> --approve <preview.json中的完整dataset值>`。摘要变化会拒绝；敏感路径与简单模式拦截不能替代人工脱敏。结果最多一个主要问题，仅供人工复核。
