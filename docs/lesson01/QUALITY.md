# 第一章 · 教师复核记录

学生只需看 [本章正文](README.md)。本页记录验证依据，暂未取得学员试学结论。

## 核对对象

- 真实工程基线为 `3710a0e020ff68ce6f4ceaeff931718859439fb8`。原第一章把图写成单次 plan → tool，本章按当前 `workflow.route`、`registry.execute`、`AftersalesService.order_status` 与 `Store._order` 逐一核对。没有把未执行的模型推理算作课堂运行结果。
- `657510bfb4f7eb1109f31783726a3748c6f327f8` 提供骨架。成品的 PostgreSQL 迁移、密码哈希、会话认证、Actor 和查询服务用于对照。课堂的 FastAPI 登录包装、路由容器、查单页与自动检查独立于成品，不挂载聊天或审批接口。单机共享练习密码，只监听本机，不能部署到公网。
- `2b8455a1971c10945f40cb175fbf076bad98a805` 的单一顶层目录 ZIP 解压后，在空文件与按正文完成两种状态运行 `web`。Chromium 经真实回环 HTTP 切换三名坐席、测试小写编号、跨店重号、拒绝、空清单和非空清单。空文件的学生路由返回 404，页面提示未注册。见 [实测画面](desk.png)。
- `3e5825732b6273c0d1561324206df02c6de86f16` 补充截图、错误提示和自动复跑。相较前一提交，页面、业务样例和路由未改变。Linux Python 3.14.10 的隔离验证环境只安装本章 requirements。学生无需重复创建这套验证环境。

## 可复核的验收

在项目根目录用 `python tests/replay_lesson01.py`，需 Docker 和本章依赖。维护脚本从正文提取 Python 代码块，逐段在临时副本写入，移动副本内的答案目录后执行。它不会替学生填原文件。使用专用课堂数据库，避免同时进行其他练习。结束后可用 `python -m lesson01 stop`。

| 检查 | 依据 |
|---|---|
| 起点与阶段 | 空文件不能通过 row，三段逐步通过 row、service、check。临时观察得到一行和零行。缺少独立函数不能通过 shift |
| 迁移练习 | 将答案中的独立实现与正文带做代码组合，再单独组合完整参考答案，两次均通过 shift |
| 反例 | 分别删门店条件、删负责人条件、写死样本、反转状态、反转排序，应逐一失败并提示对应问题 |
| 身份与数据 | 校验随机门店、临时坐席、同号订单、匿名、伪造查询参数、退出会话、状态变更与空结果。门店不匹配的 Actor 在仓储边界人为构造，正常登录不能产生该组合 |
| 完整工程 | 在同一 PostgreSQL 实例的另一个空库，以 Python 3.12.14 跑原 44 项测试及其可选 Chromium 步骤。原 12 场景使用本地模型和追踪协议替身。课堂路径本身没有模型，连替身也不需要 |

[运行记录](verification.txt)列出实测结果。行为检查能抓住常见硬编码与权限错误，无法证明学生独立完成，也不能证明所有可能输入安全。人工复查仍应看 SQL 参数绑定、每个过滤条件的业务依据、是否只读必要字段、能否解释返回路径。Windows Docker Desktop、现有 Conda 包组合、PyCharm 实机操作、实际供应商及本人试学均未在此次云端验收。

## 课程设计依据

- [LangGraph 官方客服流程](https://docs.langchain.com/oss/python/langgraph/thinking-in-graph-api) 从流程拆出职责。本章把订单读取和服务回复分别做成可单测的步骤。
- [Hugging Face 第一张图](https://huggingface.co/learn/agents-course/unit2/langgraph/first_graph) 先展示执行路径。本章用一条 D41 请求标出变量来源和流向，免修基础图语法。
- [Datawhale 第 2 章](https://datawhalechina.github.io/deepagents-in-action/chapters/ch02-quickstart/) 将运行示例与参数、输入输出相连。本章每次保存后都有独立检查点。
- [学员看过的视频](https://www.youtube.com/watch?v=jGg_1h0qzaM&t=8362s)和[作者仓库](https://github.com/iamvaibhavmehra/LangGraph-Course-freeCodeCamp)用于对齐学员熟悉的练习节奏。可核实仓库单列练习与解答，未取得指定时间段逐字稿。没有复用其旧代码。
- [中国电信岗位说明](https://wejob.chinatelecom.com.cn/wt/TELE/mobweb/v8/position/detail?postId=141512)涉及业务系统集成、权限、联调和测试。本章交付一个可复用的授权查询接口，尚不足以证明岗位胜任。

试学观察重点是学员看到交班需求后，能否不翻答案就列出输入、查询范围和输出，并在第一次报错后自行定位到层。是否继续下一章由本人试学决定。
