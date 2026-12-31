# 架构与验收手册

## 从业务问题到事务

```mermaid
flowchart TD
    U[工作台 / API] --> A[FastAPI 会话鉴权与限流]
    A --> J[按门店和坐席恢复任务或重放请求]
    J --> P[LangGraph / Qwen 结构化意图]
    P -->|缺参| C[保存待补充任务]
    C -->|再次登录后补充| J
    P -->|直接查询| Q[按订单号、门店、坐席查询]
    P -->|政策问答| R[Qwen embedding + pgvector]
    R --> W[Qwen 选段 / 逐字校验或拒答]
    P -->|工单| O[查授权订单和物流时间]
    O -->|无权| X[统一拒绝]
    O -->|有权| K[检索受控政策版本]
    K --> D[服务层核实事实与规则]
    D -->|证据不足或不符合| N[说明原因或转人工]
    D -->|符合| B[原子保存任务、草稿和请求记录]
    B -->|明确审批| T[锁草稿与订单 / 复核证据 / 正式单与审计同一事务]
    B -->|取消或超时| Z[禁止提交]
```

- `app/main.py` 组装服务。认证从 PostgreSQL 会话取身份，不信任请求或模型传来的坐席信息。PBKDF2 加盐存密码，数据库只存随机 bearer 的哈希，12 小时过期，退出删除。前端只在内存持有 token。登录每账号每分钟 10 次，问答每坐席每分钟 60 次，按数据库窗口计数。单机训练可用独立坐席密码，旧库不自动改密。
- `agents/planner.py` 复用 LangChain 结构化输出。模型提取意图，订单必须来自本轮或当前待补充任务。工单必须有显式工单用语与服务端可识别的事由，当前支持物流异常、商品破损、退款争议。多订单、矛盾订单或不支持事由不自动提交。规则词表保守，真实语境的否定和歧义仍需人审。
- `agents/workflow.py` 和 `tools/registry.py` 实现有界单 Agent。订单工具返回决定是否继续调用向量检索，证据工具返回决定是否允许草稿。复杂请求不让模型计算时差或直接写库。政策内容只作证据。无需额外多 Agent 或 MCP 服务。
- `services/rules.py` 用数据库时钟判断。仅已发货或运输中，自末次更新起严格超过 72 小时，无更新才从发货算。缺发货时间、时间倒置或未来时间拒绝自动建单。界面为东八区，判定用原始精度。破损要求已签收，收集照片由人工执行。退款争议仅建人工核实单，不发起资金操作。
- `repositories/tasks.py` 在业务轮次边界保存经过校验的槽位、响应和修订号，不保存用户原始问题。请求携带 `request_id`（32 位小写十六进制）才可幂等重试。相同请求在原版本可重放，内容冲突、状态变化或过期返回 409。并发问答通过事务级 advisory lock 串行准入，繁忙返回 429。执行中进程崩溃会回滚业务变更，下次从最后一次完成的轮次重试，已消耗的模型调用不能回滚。工具尝试单独记审计。
- `repositories/store.py` 使用参数化 SQL 和事务。新草稿 15 分钟有效。审批先锁草稿再锁订单，重新查分配关系、状态、事件、时限、规则版本与政策原文。工单、审批状态与成功审计同事务。相同草稿或同门店同订单同事件去重。物流事件由运单、状态及时间线标识；另外两类每单每类一张。旧版无事件标识的已提交工单保留，无法自动识别为同一事件。旧待审草稿失效。
- 模型与 embedding 客户端超时 12 秒，SDK 最多重试 1 次，非全流程硬截止。每轮最多两次逻辑 Chat、一次查询向量，Chat 单次限制 900 输出 token。无写操作后台重试。SQL 单语句 8 秒、等锁 3 秒。503 后先查任务与工单，按原请求重试。每轮会持有一个数据库连接直到模型返回，适合有限并发。
- `observability.py` 手动上报脱敏 Langfuse span，观察意图、工具顺序、模型、用量和命中数。请求 ID 与 Langfuse trace ID 分开。未配置时仅有本地记录。LangChain 发送用户问题给配置的模型服务，禁止输入敏感信息。数据库任务快照包含业务信息，真实上线需另做留存和删除策略、权限治理、密钥轮换、连接池、TLS、备份恢复和容量验证。

## API 操作顺序

在工作台 `/docs` 用 `POST /api/login` 获得 token，在 Authorize 使用。可独立查 `GET /api/orders/D41`。下面展示两次 `POST /api/ask` 的请求体，第二次将 task_id 和 revision 换成上次实际返回值。

```json
{"question":"为 D41 准备工单","request_id":"11111111111111111111111111111111"}
```

```json
{"question":"物流异常","request_id":"22222222222222222222222222222222","task_id":"aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa","revision":1}
```

`GET /api/tasks` 列出最近 30 项，`GET /api/tasks/{task_id}` 恢复单项。`POST /api/tasks/{task_id}/cancel` 取消待补充或待审批任务。审批必须另调 `POST /api/confirm`，请求体使用返回的 proposal_id 和 JSON 布尔值 `confirm: true`。前后用 `GET /api/tickets` 查验。拒绝越权读取、取消、重放或审批。退出用 `POST /api/logout`。

## 知识库维护与追踪

1. `data/policies` 只放全员可见、已审核的 Markdown。一个空行分隔段落，每段最多 2500 字。引用由带版本的文件名、段号、摘要和原文组成。修改可执行条款须同步更新 `services/rules.py` 和边界测试，避免规则与制度漂移。删除废止文件后重建 app 并运行索引。只修改宿主文件不会更新现有容器中的副本。
2. `python -m app.rag.index` 按模型名和 SHA256 增量处理，每批至多 10 段。拒绝空库，批次全部成功后在事务内替换并删除已撤回段落。查询比对本地清单，旧索引需重建。1024 维余弦精确检索取前 3，0.35 是待校准阈值。政策问答必须与所引一段原文一致，允许无答案。非法引用返回错误。正确摘录仍可能选错条款。
3. 真实验收时用工作台 Trace ID 在自己的 Langfuse 项目检索，检查 `aftersales-agent → qwen-intent → order_lookup → policy_lookup → assess`，展开查询向量和 pgvector 子观察。政策问答另查 `qwen-grounded-answer`，审批另查 `ticket-confirm`。核对 token 和无敏感内容。只有实际看到收集结果才能确认接通。

## 可复现自动验收

在仓库根目录、已安装 requirements.txt 的解释器中运行。下面是 PowerShell 示例，专用测试容器占用 55919。只用新的空库，测试会改权限、订单、审计约束并替换完整知识库，严禁指向日常训练库。

```powershell
docker run --name desk-v2-check --rm -d -p 127.0.0.1:55919:5432 -e POSTGRES_DB=v2_check -e POSTGRES_USER=desk -e POSTGRES_PASSWORD=test_only_local pgvector/pgvector:pg17
# 等待显示 accepting connections，再执行后续命令
docker exec desk-v2-check pg_isready -h 127.0.0.1 -U desk -d v2_check
$env:TEST_DATABASE_URL='postgresql://desk:test_only_local@127.0.0.1:55919/v2_check'
$env:TEST_ALLOW_DISPOSABLE='1'
$env:TEST_REPORT='fixture-report.json'
python -m pytest -q -s
docker stop desk-v2-check
Remove-Item Env:TEST_DATABASE_URL,Env:TEST_ALLOW_DISPOSABLE,Env:TEST_REPORT
```

若要复测浏览器，在 pytest 前额外安装测试依赖 `python -m pip install playwright`，将 `$env:TEST_BROWSER` 设为实际 Chromium 或 Chrome 可执行文件路径。未设置时仍跑真实 run.py HTTP 冒烟，跳过其中浏览器步骤。未指定独立库则只跑纯逻辑测试。测试外部端点仅回环。见 [验证记录](test-evidence.txt)。

## 真实供应商验收（本轮未执行）

只在获准计费、预算充足、独立本地训练库已建索引且服务已启动时执行。在已有 Python 环境运行，凭据从本地 .env 加载。脚本只访问本机工作台，不确认工单，会创建任务和草稿并尝试取消测试草稿。若测试中断需检查遗留任务。

```powershell
$env:ALLOW_BILLABLE_EVAL='1'
try { python -m evals.run } finally { Remove-Item Env:ALLOW_BILLABLE_EVAL }
```

对照 `evals/cases.json`，运行 11 个可联调场景，外部故障注入只在测试执行。每例核对任务状态、步骤、引用和关键词。检查失败案例与拒答，人审语义相关性。统计为完整场景延迟、成功响应的 Chat 用量、逻辑 embedding 查询数，重放不重复计数。向量 token、失败重试的账单消耗和费用以供应商实际账单为准。不要用协议测试结果推算真实模型质量或付费成本。

## 升级与回退

使用独立 Compose 项目名和新卷最简单。已有数据先停写，在原项目下用 `docker compose exec db pg_dump -U desk -d desk -Fc -f /tmp/desk-before.dump` 并用 `docker compose cp db:/tmp/desk-before.dump ./desk-before.dump` 导出到安全位置，按实际库名和用户修改。升级失败先停止新 app，在另一个空库还原备份并验证旧版本后切换，不在原库直接删除列或卷。本轮在可丢弃库验证了同版本 pg_dump 和 pg_restore，未验证真实业务库或跨版本回退。
