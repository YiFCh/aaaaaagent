# aaaaaagent

## 企业售后坐席 AI Agent · 真实项目

你是连锁零售企业 IT 部门的 Agent 开发者。售后坐席工作台使用真实百炼 Qwen API，读取 PostgreSQL 订单、物流，向量检索企业政策；工单草稿经坐席明确确认后事务入库。业务数据为虚构训练数据，但 API、模型调用、数据库、向量检索、身份权限和观察链路均为实际实现。**没有模拟模型的产品模式。** 服务失败直接报告错误。

## 先运行整个成品（只做这一件事）

将仓库下载或 clone 到本地，PyCharm 打开根目录（能看到 compose.yaml）。使用已有 Docker Desktop，无需先安装新的 Python 环境。

1. 在 PowerShell 项目终端执行：
   
   ```powershell
   Copy-Item .env.example .env
   ```
   
   打开 .env：填写你的 DASHSCOPE_API_KEY、POSTGRES_PASSWORD、DEMO_PASSWORD。默认使用 qwen-plus 和 text-embedding-v4；API Key 必须与 DASHSCOPE_BASE_URL 的百炼地域/工作空间匹配。模型调用可能计费，勿泄露密钥或提交 .env。

   已有 Langfuse 的话，在你现有项目中填写 LANGFUSE_PUBLIC_KEY、LANGFUSE_SECRET_KEY、LANGFUSE_BASE_URL。Docker 内 app 访问宿主机 Langfuse，例如 http://host.docker.internal:3000（以实际端口为准）。不用另建 Langfuse，不填三项则不上传追踪；模型仍是真实运行。

2. 启动：
   
   ```powershell
   docker compose up -d --build
   docker compose logs -f app
   ```
   
   等 app 启动成功，Ctrl+C 退出日志（不停止服务）。数据库迁移和虚构种子订单自动建立；此时不请求模型。

3. 创建真实政策向量索引（明确调用 embedding API，可能收费）：
   
   ```powershell
   docker compose exec app python -m app.rag.index
   ```
   
   把政策 Markdown 文档段落真实向量化并保存到 pgvector；再次执行会复用未改变的段落。

4. 浏览器打开 **http://127.0.0.1:8000**。登录 Lin，密码是你自己初次填写的 DEMO_PASSWORD。点「查订单」应查到 D41 已发货，点「查政策」应显示回答与检索来源。点击「申请工单」后检查列表为空，再确认提交，查看正式工单。退出、登录 Mei，再查 D41 不应允许。追踪栏的 Langfuse Trace ID 可到你的 Langfuse 项目 Traces 中搜索（异步收集可能需等待）。

**然后只打开 [第一章：跟着老师理解和开发完整真实功能](docs/lesson01/README.md)。** 不用先读所有文件。

## 架构

```text
浏览器 UI → FastAPI 登录 / 认证
                ↓ 可信身份、用户问题
        LangGraph START → plan → tool → END
                            │       │
                      Qwen Chat API │
                                    ▼
                          工具 → 业务服务 → 数据访问
                                 │              │
                  Qwen embedding → RAG ← PostgreSQL/pgvector
                  Qwen 政策回答  ← 真实检索片段
                                 │
                              Langfuse
```

```text
app/
├── api/routes.py          # 登录、查询、确认接口
├── auth/                  # 密码哈希、会话认证
├── agents/                # LangChain Qwen 调用 + LangGraph
├── tools/registry.py      # 受控业务工具
├── services/              # 售后业务规则
├── repositories/store.py  # PostgreSQL 查询、事务、权限
├── migrations/            # 版本化 SQL
├── rag/                   # 真 embedding、pgvector 检索、索引
├── observability.py       # Langfuse 观察
└── static/index.html      # 工作台页面
compose.yaml + deploy/     # 容器化
data/policies/             # 虚构企业政策
tests/                     # 自动验证
docs/                      # 课程入口、技术与验收
```

## 开发者入口（不是今天先学的东西）

- 接口文档：http://127.0.0.1:8000/docs
- 健康状态：http://127.0.0.1:8000/health（配置就绪不等于真实模型或 Langfuse 已验证）
- 停止：docker compose down，保留数据库卷。
- 本机 PyCharm 调试：只启动数据库（docker compose up -d db），在已有 agentic 环境安装 requirements.txt，运行 run.py。数据库宿主端口 55432，避免常规 5432 冲突。此时 Langfuse 地址用本机实际地址。
- [工程与验收说明](docs/engineering.md)。这是真实实现的教学参考项目，不是已经达到生产交付标准的系统；仅绑定本机，禁止直接暴露公网。
