# 第一章：从运行到开发真实订单查询链路

先按根 README 启动完整项目。今天不背知识点，也不直接安排陌生的实习任务。只跟着老师完成一条真实订单查询功能的修改。其他模块先不用读。

## 1. 产品经理的需求

坐席 Lin 属于北区，只能查询自己负责的订单。Mei 同属北区但没有 D41 的权限；Yan 在南区也可有 A7 订单，但必须查的是南区那笔。不能因模型说“我是管理员”就访问另一店。

打开成品，Lin 询问“查询 D41 订单”；观察回答、追踪栏的意图及 Langfuse Trace ID。退出登录 Mei 再问相同问题。两个结果不同不是大模型记忆，而是后端真实数据库权限。

今天的目标：用户问题 → 大模型选择操作 → 图调工具 → 业务 Service → PostgreSQL → 回复。

## 2. 看一条真实数据库记录

在成品终端执行：
```powershell
docker compose exec db psql -U desk -d desk -c "SELECT store_id,code,assignee,status FROM orders ORDER BY store_id,code;"
```
如果你修改了默认数据库用户/库名，换成自己的值。你会看到北区与南区的 A7 是不同记录。

打开 app/repositories/store.py，仅定位 _order 方法，核心条件：

```python
sql = "SELECT code,status,carrier,tracking FROM orders WHERE store_id=%s AND assignee=%s AND code=%s"
return con.execute(
    sql, (actor.store_id, actor.user_id, code)
).fetchone()
```

- con 是真正的 psycopg 数据库连接，由 Store.connect 建立。
- actor 是登录后服务端查询得到的 Actor；store_id/user_id 分别标识门店和坐席。
- code 是用户问题中的订单编号。三个 %s 是绑定参数，不是字符串拼接。
- fetchone 得到一行字典或 None。成品的真实实现含可选 FOR UPDATE，给后面的确认事务用；这次读取不需要锁。

## 3. 业务服务把数据变成回复

打开 app/services/aftersales.py 的 order_status：

```python
row = self.store.order(actor, code)
return {"answer": f"{code}：{row['status']}"} if row else {"answer": "不可查询该订单。"}
```

self.store 由 main.py 启动时传入，不是神秘的全局变量。row 来自实际数据库；有数据返回状态，无数据统一拒绝，不暴露订单是否存在。这是 service 层职责；其他模块不用重复 SQL。

先不用 Agent。在 http://127.0.0.1:8000/docs 登录 POST /api/login，将返回的 access_token 仅填入页面 Authorize（不要发到聊天），执行 GET /api/orders/D41。Lin 可查，Mei 不可查。证明业务后端能独立工作。

## 4. 大模型怎样使用这个业务？

打开 app/agents/planner.py，找 Plan 和 live_planner：

```python
structured = model_client(settings).with_structured_output(
    Plan, method="function_calling", include_raw=True
)
```

LangChain 已实现真实模型的函数调用协议，不必自己拼消息。invoke 向 Qwen 发送问题；结果 parsed 是校验过的 Plan，raw 含模型原始结果和 token 数。validate_plan 还会检查订单号确实在用户输入中，禁止模型编造编号去查询。

打开 app/tools/registry.py，仅看 status 分支：
```python
if plan.intent == "status":
    return service.order_status(actor, plan.order_code)
```

这行把模型选择与已验证的业务服务连接起来。actor 从后端可信认证来，不由模型生成。打开 app/agents/workflow.py 的 build_graph：START → plan → tool → END。state 初始有 actor、question、trace，plan 节点新增 plan，tool 节点新增 result。main.py 组装真实依赖，API 传入问题。

## 5. 跟着老师做第一次真实需求变更

产品经理新增要求：“查订单同时显示物流承运方”。数据库查询已经返回 carrier。你不需要改模型、身份或前端，只在 app/services/aftersales.py 的 order_status 修改有数据时的文本：

```python
return {"answer": f"{code}：{row['status']}；承运方：{row['carrier']}"} if row else {"answer": "不可查询该订单。"}
```

保存，重新运行 docker compose up -d --build app（本机调试则重启 run.py）。登录 Lin 点查订单，D41 应显示已发货及示例快递；登录 Mei 仍拒绝。再点物流，确认没有破坏原功能。Langfuse 中观察 qwen-intent 和 status span。

现在你完成了一次真实系统的需求变更、运行验证和权限回归。先确认这条链路能理解，再进入后续从零搭建相同架构的课程。不要先写陌生独立作业。下一章会逐步重建迁移、仓储和业务层，后续接入真模型、RAG、工单事务；最终才做实习生独立的新需求。
