# 什么时候才需要 Key？先分清三种实验

这次交付中，冻结集、pytest 和同一条发布链路均在本机执行；没有给 DeepSeek、百炼或模型 Judge 发请求。没有实测云延迟或在线准确率。**只想学习或面试演示时，到第一步即可。** 下面第二、三步由你自己在确认费用后操作，二者互不依赖。所有 PowerShell 示例从本项目根目录开始。

## 1. 不花钱：跑报告、看报价
```powershell
$py = (Resolve-Path .\backend\.venv\Scripts\python.exe).Path
& $py -B scripts/test_offline.py
& $py -B scripts/eval_frozen.py
& $py -B scripts/offline_chain.py
& $py -B scripts/manual_compare.py
& $py -B scripts/manual_compare.py --limit 10 --repeats 3
```
最后两条仅打印预算，没 Key 也没关系。第一条在隔离配置下运行（需要先安装 backend/requirements.txt）。单进程运行，不需要前端、GPU、Docker、云账号；E2E 用临时 SQLite、模拟 GitHub 数据和写适配器，不触碰真实 PR。

### 预算怎么算（2026-12-03 核对，人民币）
选 [DeepSeek V4 Pro 官方报价](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/) 的高峰、输入缓存不命中价；每百万输入 9 元、输出 27 元。低峰分别 4.5、13.5。 [阿里云百炼北京 text-embedding-v4](https://help.aliyun.com/zh/model-studio/embedding-interfaces-compatible-with-openai/) 每千输入 0.0005 元（同步普通调用），默认 1024 维，每批最多 10 条。两者是不同服务，两个账号/Key；Codex 不是项目运行时的 Embedding 接口。
- 假定每个方案每题每轮**所有调用合计** 12,000 输入、1,600 输出：0.1512 元。2 题 × 2 方案 × 1 次 = 0.6048 元；另给 1 万 embedding token 留 0.005 元，合计约 **0.61 元**。
- 10 题 × 2 方案 × 3 次 = 9.072 元；另给 10 万 embedding token 留 0.05 元，合计约 **9.12 元**。
- 示例不是包价，也不是需要充值的金额。上下文/思考、重试、索引资料大小等改变费用；未计云主机、存储、税差、单独部署的 Milvus 或其他模型。不启用第三方 Judge 或付费重排。实验脚本本身不调用 embedding。正式计费以服务商当时账单为准。

## 2. 只比较模型编排：仅需 DeepSeek Key，不需 Milvus
先在本机项目根目录创建已受 .gitignore 排除的 .env，不覆盖已有配置。填写 LLM_API_KEY 和 LLM_MODEL=deepseek-v4-pro。**不要把 Key 发到聊天、截图、日志或 git**。脚本固定访问官方 DeepSeek 地址。先在服务商侧确认额度，设置可用的限额/余额提醒。
```powershell
# 以下带 --execute 的命令才会发付费请求；只运行你批准的一条。
& $py -B scripts/manual_compare.py --execute --limit 2 --repeats 1 --budget-cny 2 --out .data/manual-smoke-01.json
# 冒烟通过、重新核对预算后才考虑这一条
& $py -B scripts/manual_compare.py --execute --limit 10 --repeats 3 --budget-cny 12 --out .data/manual-full-01.json
```
输入限定为 10 道虚构评审的只读 fixture，不上传你的仓库、不发评论。单 Agent 用工具后综合；多 Agent 两位专员分别取证、再综合。两方共用同一模型、题面、工具、调用上限与总输入预算；顺序交替，参考答案不进提示词。**这测的是分解与综合，不是线上 ChatAgent 对生产 DAG 的完整 A/B。** 脚本拒写已有输出；中断用新文件名并记录失败试次，不重跑直到成功才统计。预算预检是本地的保守估算，供方记账才是权威；中断、网络不确定或 usage 缺失时先去控制台核账。
打开 JSON，分别看 decision、引用集合、工具轨迹、耗时、token 和无效样本。即使 ID 一致，也要对照原文人工判断理由是否由这些证据支持。不要拿离线 30/30 冒充这里的成绩。

## 3. 验证应用里的真实 RAG：DeepSeek + 云 embedding，不在本机加载模型
1. 在 DeepSeek 控制台获取聊天 Key；在百炼北京业务空间开通模型、获取对应 Key 和 Workspace ID。使用 [百炼文档](https://help.aliyun.com/zh/model-studio/embedding-interfaces-compatible-with-openai/) 提供的该地域专属 Base URL。**不把 DeepSeek Key 填到百炼。** 对照 [非秘密模板](cloud-example.env) 设置 .env。不改系统环境变量。若 backend/.env 已存在，核对其不会覆盖根配置。
2. 为这次实验使用**新 SQLite 文件、单独的 Milvus 实例/集合**。模板库位于 .data/cloud-lab.sqlite3。不要沿用 deterministic/其他模型的向量，不重建已有业务库。若本机已有同名容器、19530/9000/9001/9091 端口占用或内存不足，使用自己的独立 Milvus 服务，把模板 MILVUS_URI 换为该地址；不要停别人的服务。无 Docker/资源有限，先只做第 2 节。新机器上，如确实选择本地 Milvus，仓库 compose 的 etcd、minio、milvus 三个服务即可；先查看配置和磁盘/内存余量，**不需要 PostgreSQL、Redis 或 CUDA**。本次交付未启动 Docker 或实测云向量库。
```powershell
New-Item -ItemType Directory -Force .data | Out-Null
# 仅在独占且上述端口空闲的环境任选；它会启动容器：
# docker compose -p devflowlab up -d etcd minio milvus
& $py scripts/cloud_runtime.py                    # 只核对本地配置，无云请求
& $py scripts/cloud_runtime.py --probe-embedding  # 手动批准后：一个真实付费 embedding；应返回 1024
# 准备虚构仓库（索引动作视配置可能调用 embedding）
Push-Location backend
$env:PYTHONPATH = (Get-Location).Path
try { & $py ..\scripts\seed_demo_data.py } finally { Remove-Item Env:\PYTHONPATH; Pop-Location }
& $py scripts/cloud_runtime.py --serve --port 8001 # 前台运行，Ctrl+C 停止
```
3. 另开一个 PowerShell，回到仓库根目录。以下仅用课程自带的两行公开样例，不连接/同步真实 GitHub：
```powershell
$api = 'http://127.0.0.1:8001'
Invoke-RestMethod "$api/health"
$repo = (Invoke-RestMethod "$api/api/repos" | ForEach-Object { $_ } | Where-Object full_name -eq 'course-demo/devflow-sample-api' | Select-Object -First 1)
$id = $repo.id
if (-not $id) { throw '先确认 seed 使用的是本次 .env 指向的新数据库' }
Invoke-RestMethod "$api/api/rag/repositories/$id/config" -Method Patch -ContentType application/json -Body '{"rerank_enabled":false}'
curl.exe -fsS -F 'file=@docs/evidence/cloud-public-fixture.md' "$api/api/rag/repositories/$id/documents"
Invoke-RestMethod "$api/api/rag/repositories/$id/documents"
Invoke-RestMethod "$api/api/rag/$id/status" | ConvertTo-Json -Depth 8
$b = @{question='Does ERR_AUTH_401 affect v1.2?'} | ConvertTo-Json
Invoke-RestMethod "$api/api/rag/$id/search" -Method Post -ContentType application/json -Body $b | ConvertTo-Json -Depth 12
Invoke-RestMethod "$api/api/rag/$id/ask" -Method Post -ContentType application/json -Body $b | ConvertTo-Json -Depth 12
```
**202 只表示入队。** 等文档处理成功且 chunk 数大于 0，再搜。检查 runtime 不是 degraded、实际向量库可用、配置/集合是本次模型；检索 trace 应有向量证据，不要把 fulltext 降级算成向量成功。问答的来源 ID 应能回指本次上传的那段文本。再将问题中的版本替换为 v9.9，应该没有能证明该关系的证据；记录实际 gate 决策、引用和生成模式。502/503、Key 地域不对、模型或维度不符时停止，不反复付费重试。
4. 保存脱敏结果，去两个控制台核账。Ctrl+C 停 API。仅对你刚启动的独占 compose 项目用 `docker compose -p devflowlab stop etcd minio milvus`，不删除已有卷。演示时不要打开真实写回；无需 GitHub Token。
