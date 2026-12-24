# System Design · API-only edition

PowerShell、HTTP 客户端或其他服务直接向 FastAPI 提交请求，不需要独立 Web 前端。后端管理仓库、对话、工具、Agent 以及运行记录。演示用 SQLite；完整模式使用 PostgreSQL 和 Milvus。

```mermaid
flowchart TD
  Client[HTTP client] --> Backend[FastAPI]
  Backend --> Agents
  Backend --> DB[(SQLite demo / PostgreSQL)]
  Agents --> GitHub
  Agents --> LLM
  Agents --> Retrieval[RAG / optional Milvus]
```
