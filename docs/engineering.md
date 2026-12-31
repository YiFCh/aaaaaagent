# 工程与验收

## 官方依据
- [百炼 OpenAI 兼容接口](https://help.aliyun.com/zh/model-studio/compatibility-of-openai-with-dashscope/) 与 [Function Calling](https://www.alibabacloud.com/help/en/model-studio/qwen-function-calling)：qwen-plus，用户选择自己 API Key 对应地域和工作空间；LangChain 使用供应商真实工具调用。
- [百炼 Embedding 接口](https://help.aliyun.com/zh/model-studio/embedding-interfaces-compatible-with-openai/)：text-embedding-v4、1024 维、批量不超过 10；OpenAIEmbeddings 发送原始字符串，不使用 OpenAI tokenizer 切词。
- [pgvector](https://github.com/pgvector/pgvector)：vector(1024) 余弦距离；小语料用精确检索而非无必要 ANN。0.35 只是教学初始阈值，真实模型准确率仍待评测。
- [Langfuse SDK](https://langfuse.com/docs/observability/sdk/overview)：Python SDK 4 支持自建 v3（≥3.63.0）及 v4。用独立 OpenTelemetry provider 收集真实的 agent、模型、工具、嵌入与检索观察，手动记录意图、model、token usage、命中数和布尔结果，不上传原问题、完整答案、用户账号、订单号、credentials。异常仅标记类名。生产真实敏感数据上线前仍需审查日志与监控设置。

## 关键实现
- 身份：密码随机盐 PBKDF2，数据库只存随机 bearer token 的 SHA256 哈希，12 小时过期；退出删除会话。三位种子坐席共享初始化时配置的学习密码，仅用于本机实验；第一次创建后不会覆盖现存哈希，修改 .env 的 DEMO_PASSWORD 不会修改数据库密码。
- 查询：订单号 + 店铺 + 分配的坐席。模型不能控制身份，订单号必须确实出现在输入中。
- 工单：草稿与确认接口分开；确认事务锁草稿及业务订单、重新检查授权、检查过期及唯一约束。相同草稿重复提交返回同一单，不同草稿的业务去重是下一阶段需求。
- RAG：Markdown 段落 + SHA256 与模型名检测变更；主动索引才消耗 embedding 额度。查询实际向量、PG 排序、Qwen 基于取回资料生成回答并验证引用来源 ID。引用合法不等于模型事实准确；共享政策库还未做私有文档权限。
- 工作流：一个有限图，单轮明确问题。没有复杂会话持久化、异步多 Agent，不强行引入没有业务必要的复杂框架。

## 现有 Langfuse
Windows/macOS Docker Desktop 使用 host.docker.internal，Linux Compose 添加 host-gateway；宿主机已有 Langfuse 地址/端口以实际可信部署为准。PyCharm 本机模式使用实际 localhost 地址。如果实例位于另一个 Docker 网络，可在明确知道对应网络和服务域名后把 app 接入该网络。不要修改原 Langfuse 的防火墙。
登录工作台询问订单，检查 trace ID；查询退货政策，再检查观测树中 qwen-intent、query-embedding、pgvector-cosine-search、qwen-grounded-answer。实际 Langfuse 收集需以项目 Traces 中真实记录确认，配置标志不是连通保证。
数据库宿主端口 55432，容器内部 5432。应用宿主端口 8000，Compose 仅监听 127.0.0.1。若端口被占用改映射。停止 compose 保留卷；不要误用 down -v。

## 研发路线与后续
第一章先理解并做一个真实需求变更；下一章按照真实开发顺序重建 1) PostgreSQL 迁移+读取；2) 登录/鉴权/业务接口；3) Qwen/LangGraph 工具选择；4) 企业 embedding 政策知识库/引用；5) 人工确认及工单事务；6) Langfuse、评测、部署和回滚。后续章节尚未完成，首课需要实际试学反馈，然后才发布未知需求实习任务。

## 未完成验收
虚构业务数据并非真实企业生产数据；真实模型和公司已有 Langfuse 需用户自行配置后验证。缺少生产 SSO/RBAC、登录限流、密钥治理、HTTPS、连接池、迁移回滚、备份恢复、分布式负载、会话持久化及真实模型评测。禁止直接暴露公网。自动测试不等于真实学员验收或 95 分课程。

见 [实际验证记录](test-evidence.txt)。

### 自动检查复现（测试环境）
在独立的临时 PostgreSQL 库上设置 TEST_DATABASE_URL 和 TEST_ALLOW_DISPOSABLE=1 后执行 python -m pytest -q -s。测试会建表、插入训练数据、修改临时订单并执行并发确认；切勿把它指向业务库或日常练习库。测试仅使用 loopback 假模型与 telemetry 接收端验证 SDK 请求/响应协议，数据库和向量检索是真实的。测试没有外部 API 调用，不会产生模型计费。没有指定可丢弃库时整合测试会明确跳过。测试 run.py 用端口 8000，先停止正在运行的学习系统避免冲突。
