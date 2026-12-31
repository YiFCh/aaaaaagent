# 连锁零售售后坐席 Agent

## 从这里开始 · 第一章

**[打开第一章，跟着做带权限的订单查询](docs/lesson01/README.md)**

用 PyCharm 打开能看到 `app`、`docs` 和 `lesson01` 的项目根目录。启动 Docker Desktop，在已有 `agentic` 环境的终端执行 `python -m lesson01 start`。只写 `lesson01/orders.py` 这个空文件。先亲手交付查单接口，再独立实现交班清单。

**第一章不需要 API Key、.env 或模型费用。** 遇到缺包提示看第一章开头的排错框。学完先反馈试学体验，下面是完整项目的独立联调说明。

---

## 旗舰项目做什么

坐席可以直接问 **“帮我查 D41 为什么一直没有物流更新；按照公司的政策，符合条件就准备物流异常工单。”** 工作台展示发货、最后更新、政策原文和判断。物流停滞的原因仍需承运方核实，坐席明确审批后才提交正式工单。

这是本机工程教学参考项目。订单、人员、政策均为虚构训练数据。模型使用百炼 Qwen Chat 和 embedding，业务数据进入 PostgreSQL / pgvector，追踪可连接已有 Langfuse。应用没有离线模拟模式。只用虚构信息，勿暴露公网。

## 完整成品联调（试学第一章时跳过）

1. 使用 Docker Desktop，在 PyCharm 打开本分支根目录。已有旧版时先停旧服务并保留数据卷。下面用新项目名隔离数据库。**已有 .env 不要覆盖**。

   ```powershell
   if (!(Test-Path .env)) { Copy-Item .env.example .env }
   ```

   本地编辑被 Git 忽略的 `.env`。填写与地域匹配的 `DASHSCOPE_API_KEY`、`POSTGRES_PASSWORD` 和 Lin 的 `DEMO_PASSWORD`。建议同时为 Mei 和 Yan 填不同的 `MEI_PASSWORD`、`YAN_PASSWORD`，两项都留空则是单人练习共享密码。坐席密码只在首次创建时生效。不要粘贴到聊天、提交或分享配置文件。

   已有 Langfuse 时填写示例中三个 LANGFUSE 变量，容器访问宿主机可用 `http://host.docker.internal:3000`，端口按自己的部署。三项均空则不上报。

2. 启动并检查服务。首次启动会迁移数据库和插入样本，**不会请求模型**。

   ```powershell
   docker compose -p deskv2 up -d --build --wait
   docker compose -p deskv2 ps
   Invoke-RestMethod http://127.0.0.1:8000/health
   ```

   此时可打开 [工作台](http://127.0.0.1:8000) 登录，也可在 [/docs](http://127.0.0.1:8000/docs) 登录后用 Authorize 调 `GET /api/orders/D41`。未建索引时 `policy_indexed` 为 false。启动失败查 `docker compose -p deskv2 logs --tail 60 app`，不要分享含敏感信息的原始日志。

3. **仅在确认模型计费后**建索引。此命令会调用 embedding，工作台发问也可能产生费用。

   ```powershell
   docker compose -p deskv2 exec app python -m app.rag.index
   ```

   当前应有 13 段。再次执行应复用未改段落。登录 Lin，点「排查 D41 并准备工单」，核对已超过 72 小时、物流政策 v2、待审批和正式工单列表。先试取消，再重新申请并明确提交。重复审批同一事件仅留一张单。

4. 输入“为 D41 开工单”，应要求说明事由。退出登录，再次登录，点击最近的待补充记录，输入“物流异常”。换 Mei 询问 D41 应被拒绝。用已签收的 H20 申请物流延误应无草稿。F18 初始仅一小时前更新，时间随真实数据库时钟推进。

   停止用 `docker compose -p deskv2 down`，保留卷。以后仍用同一项目名。不要对练习库使用 `down -v`。

## 开发和验收

无需新建 Conda 环境。若想在 PyCharm 断点调试，先停止容器 app，保留 db。在已有 agentic 环境检查 `python -V` 与 `python -m pip install --dry-run -r requirements.txt`，确认依赖变动可接受再安装并运行 `python run.py`。数据库默认 127.0.0.1:55432，Langfuse 地址改为本机实际地址。遇到依赖冲突可直接使用上面的容器方案。Linux Python 3.14.10 已通过协议套件，Windows、现有 Conda 包组合和真实供应商尚待核验。

- [架构、复现测试与真实联调](docs/engineering.md)
- [实际证据与限制](docs/test-evidence.txt) · [逐项评测](docs/evaluation-compose.json)
- [开发断点、提交与后续阶段](docs/DEV_STATUS.md)
