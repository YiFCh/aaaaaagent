# 第一章　同一笔 D41，为什么 Lin 能查，Mei 不能？

> **今天你是接订单系统的 Agent 开发者。** 客服主管要一个能给工作台和 Agent 共用的查单功能。坐席只能查本店分给自己的订单。别人负责和根本不存在的订单，回复必须一模一样。
>
> **交付**　从空文件写出 `GET /api/orders/{code}`，再独立完成一张交班清单。
>
> **现在打开**　PyCharm 打开解压后能看到 `app`、`lesson01`、`docs` 的那一层。只编辑 **`lesson01/orders.py`**。它起初是空的。把这页留在旁边，全程在项目根目录运行命令。
>
> **成品对应**　`app/repositories/store.py` 查数据，`app/services/aftersales.py` 组织回复，`app/api/routes.py` 接请求。今天先把三个职责写在一个文件，不需要打开这些成品文件。

## 1　先亲眼看见这条权限规则

启动 Docker Desktop。在 PyCharm 底部打开 Terminal，确认使用已有的 `agentic` 环境。如果尚未激活，先执行 `conda activate agentic`。然后运行两行。

```powershell
python -V
python -m lesson01 start
```

**没有密钥也能做完整章。** 这里用独立的 PostgreSQL / pgvector 容器和虚构训练订单。第一次需要下载镜像。无需复制 `.env`、配置 Qwen、启动完整应用或建立政策索引。保留现有 Python，3.14.10 已在 Linux 走通本章，Windows 仍待试学。

<details>
<summary>只有出现缺包提示或启动报错才展开</summary>

- 先看 `python -c "import sys; print(sys.executable)"` 是否指向 `agentic`。提示缺包时先预览 `python -m pip install --dry-run -r lesson01/requirements.txt`。确认不会破坏已有项目后执行 `python -m pip install -r lesson01/requirements.txt`，再跑 `start`。只需本章依赖。FastAPI 负责接口，psycopg 连库，Uvicorn 提供网页，httpx2 支持测试客户端。
- `No module named lesson01` 通常是目录错了。用 `dir` 确认能同时看到 `app` 和 `lesson01`。不要点 `orders.py` 旁的绿色三角，它只定义函数。
- Docker 连接失败先看 `docker info`，确认 Desktop 已启动并使用 Linux 容器。端口被占用时，用 `docker ps` 看 55431 的使用者，勿删除别的数据库。镜像拉取失败先检查 Docker 网络。
- 如果复制命令后看到 `>>>`，你在 Python Console。换到底部的 Terminal。
</details>

等到终端最后出现这四行。拿手遮住最后一行，先猜 Yan 会看到什么。

```text
lin D41 → D41：已发货
mei D41 → 不可查询该订单。
lin A7 → A7：未发货
yan A7 → A7：运输中
```

这四行由成品查询服务读库得到。启动器用 FastAPI 测试客户端在进程里登录并发送请求。**此时你自己的查询还没有写。** 要看实际页面也可以执行 `python -m lesson01 web`，打开 [第一章查单台](http://127.0.0.1:8011)，密码 `desk01`，选择「成品对照」。查完回终端按 Ctrl+C，数据库仍在。稍后会用同一页验收你的接口。

把刚才的结果和数据库对起来。复制下面一行，这是观察训练数据的管理员操作，坐席页面不会取得整张表。

```powershell
docker compose -f lesson01/compose.yaml exec db psql -U student -d desk_lesson01 -c "SELECT store_id, code, assignee, status FROM orders ORDER BY store_id, code;"
```

重点看这三行。

| store_id 门店 | code 单号 | assignee 负责人 | status 状态 |
|---|---|---|---|
| N | A7 | lin | 未发货 |
| N | D41 | lin | 已发货 |
| S | A7 | yan | 运输中 |

Lin 和 Mei 都在 N。只写门店和单号，Mei 也能拿到 D41。只写单号，A7 会匹配两行。**先让查询只剩下允许看的记录，再取结果。** 随便取第一行之后再想办法补权限，可能已经取错了门店。

## 2　接到需求，空文件第一行写什么？

先别想 LangGraph。用一句话把请求说完。

> 拿到登录人 `a` 和订单号 `code`，用连接 `con` 去查。找到就给我一行，找不到就给我 `None`。

这句话就决定了第一个函数的参数和返回值。再把调用者画上去。

```text
浏览器 GET /api/orders/d41       登录令牌
            │                       │ 服务端验证会话（已提供）
            ▼                       ▼
       code = "d41"           a = Actor(user_id="lin", store_id="N")
            └───────────┬───────────┘
                        ▼
      接口 order 统一大写，把 a 和 "D41" 交给业务层
                        ▼
      业务 order_status 打开连接 con，调用 find_order
                        ▼
      查询 find_order 让 PostgreSQL 同时检查三项
                 ┌──────┴──────┐
             一行字典          None
                 └──────┬──────┘
                   业务层组装回复
                        ▼
                    接口返回 JSON
```

如果熟悉 SSM，可以把三层分别对照 Controller、Service、Mapper。请求从上往下走，今天写代码从最下面开始。这样即使接口还没写，也能证明数据库这一步做对了。已会的图、节点、边等概念直接免修。

## 3　第一块　从数据库取一行

在空白的 **`lesson01/orders.py`** 写下面这一块。先写 `def` 那一行，逐个指出三个输入的来处，再接着写函数体。

```python
def find_order(con, a, code):
    sql = """
        SELECT code, status
        FROM orders
        WHERE store_id = %s AND assignee = %s AND code = %s
    """
    # 三个值的顺序跟上面的三个占位符一致
    params = (a.store_id, a.user_id, code)
    cursor = con.execute(sql, params)
    return cursor.fetchone()
```

跟着 Lin 查 D41 走一遍，先弄清每次赋值后手里多了什么。

| 写完哪一行 | 此时手里有什么 | 为什么留着它 |
|---|---|---|
| `sql = ...` | 一段多行字符串 | 描述想取哪两列、需要哪些限制。此时还没查库 |
| `params = ...` | 元组 `("N", "lin", "D41")` | `a.user_id` 表示登录账号，表里把负责人的账号叫作 `assignee`。两个名字不同，值可以比较 |
| `cursor = ...` | 本次查询的游标 | `con` 是已经连上 PostgreSQL 的连接。执行后要从游标读取结果，不能把游标当订单 |
| `return cursor.fetchone()` | `{"code": "D41", "status": "已发货"}` 或 `None` | 成品连接配置了字典行。表中门店和单号联合唯一，所以这条查询最多一行 |

`%s` 交给 psycopg 绑定。不要在它外面加引号，也不要用 f-string 拼 SQL。这里只取两列，运单号不应跟着状态一起返回。

**保存，马上验收。**

```powershell
python -m lesson01 row
```

```text
lin D41 → {'code': 'D41', 'status': '已发货'}
mei D41 → None
通过 · row
```

这次是检查器调用你写的函数，给它连接、测试身份和编号。第二行为什么是 `None`？把参数纸上改成 `("N", "mei", "D41")`，第二个条件对不上，整行就不会返回。若这里已经错了，先修 SQL。想看实际传值，可暂时在 `cursor =` 前加 `print(params)`，观察后删掉。不要打印密码或令牌。

## 4　第二块　把结果变成坐席能用的答复

仍在 **`lesson01/orders.py`**，保留第一块。空一行，顶格追加。这里把本章需要的导入放在首次使用处，最后可移到文件顶部。

```python
from lesson01.runtime import store


def order_status(a, code):
    with store.connect() as con:
        row = find_order(con, a, code)

    if row is None:
        return {"answer": "不可查询该订单。", "denied": True}
    return {"answer": f"{code}：{row['status']}"}
```

- `store` 是启动器已配置好的成品 `Store` 对象。`with` 进入时拿连接，`as con` 把这个连接命名为 `con`。离开缩进块时自动释放连接。
- `row = find_order(...)` 把第一块 `return` 出来的值接住。它已经是读进内存的一行或 `None`，所以退出连接后仍能判断。
- 先判断 `None`。如果先写 `row['status']`，Mei 一查就会触发 `NoneType` 错误。同一句拒绝也防止别人拿接口试探订单是否存在。
- `answer` 给人读，`denied` 给调用方判断。Python 里写布尔值 `True`，发到浏览器的 JSON 里会变成 `true`。成功回复只含 `answer`，用中文全角冒号。

```powershell
python -m lesson01 service
```

前两行仍是第一步，接下来应看到下面三行。

```text
lin D41 → {'answer': 'D41：已发货'}
mei D41 → {'answer': '不可查询该订单。', 'denied': True}
通过 · service
```

试着不用看代码说出差别。第一块返回数据库能给出的事实，第二块决定哪些信息能让客户看到。以后回复文案变更，只动第二块即可。

## 5　第三块　让浏览器调用你写的业务

在 **`lesson01/orders.py`** 顶格追加最后一块。先看请求 `GET /api/orders/d41`。订单号来自地址，坐席身份来自登录，两者由不同的代码提供。

```python
from fastapi import Depends
from lesson01.runtime import actor, router


@router.get("/orders/{code}")
def order(code: str, a=Depends(actor)):
    return order_status(a, code.upper())
```

1. `router` 已经有 `/api` 前缀。装饰器把 GET 请求登记到 `order` 上。花括号里的 `code` 与函数参数同名，FastAPI 把 `"d41"` 传给它。
2. `actor` 是启动器提供的身份校验函数。`Depends(actor)` 告诉 FastAPI 每次请求先验证令牌、查会话，再把结果放到 `a`。这里传函数本身，不写 `actor()`。未登录时返回 401，业务函数根本不会运行。
3. `code.upper()` 产生 `"D41"`，正好匹配库中编号。把它和 `a` 一起传入上一块，再由 FastAPI 把返回的字典序列化为 JSON。即使有人往地址后面加 `?user_id=lin`，也不能把 Mei 变成 Lin。

```powershell
python -m lesson01 check
python -m lesson01 web
```

先确认出现 `通过 · check`。第二条命令在前台启动真实 HTTP 服务，终端继续等待很正常。打开 [第一章查单台](http://127.0.0.1:8011)，输入课堂密码 `desk01`。**这回选「我的订单接口」**。看结果上方的路径，应为 `GET /api/orders/...`，如果出现 `/reference/` 就还是成品对照。

| 操作 | 你应该看到 |
|---|---|
| Lin 查小写 `d41` | `D41：已发货` |
| 点「退出换人」，Mei 查 `D41` 和 `Z404` | 两次都拒绝，回复字段完全一样 |
| Lin 和 Yan 分别查 `A7` | 分别是未发货、运输中 |

<details>
<summary>对照实测截图，确认自己打开的是学生接口</summary>

![第一章查单台，Lin 使用自己的订单接口查询小写 d41](desk.png)

</details>

如果浏览器提示「尚未注册」，先确认 `order` 的装饰器写在函数上方，路径没有第二个 `/api`。若出现 422，检查是否漏写 `Depends(actor)`，导致 FastAPI 把 `a` 当成必填查询参数。500 时先看运行 `web` 的终端，从最后一处指向 `orders.py` 的行号开始查。

回到终端按 Ctrl+C。每次改动后重新运行 `web` 才会加载新代码。**在这里停也可以**，代码保留在本地。下次先跑 `start`，再跑 `check` 即可回到这个断点。

### 它怎么接回旗舰 Agent？

真实项目还有一条入口。用户说“查询 D41 订单”，`POST /api/ask` 经 Qwen 生成计划并校验编号，LangGraph 的 `route` 在意图为 `status` 且订单号齐全时走 `status` 节点。`app/tools/registry.py` 中这条分支调用 `service.order_status(actor, plan.order_code)`。身份仍由服务端传入。以后即使模型选错工具，也不允许它代替 SQL 做授权。

| 你的代码 | 成品里的位置与差别 |
|---|---|
| `find_order` | `Store._order` 还取物流字段，审批时可加行锁。`Store.order` 负责开连接 |
| `order_status` | `AftersalesService.order_status` 通过 `self.store.order` 查单。你的函数把开连接也写在这里，少一次跳转 |
| `order` | `app/api/routes.py` 中的 `GET /api/orders/{code}` 和你用的是同一回复约定 |

本章复用了成品的迁移、连接、密码校验、会话和身份对象。练习页与路由装配只服务本章，未启动 Qwen、LangGraph 推理、向量检索或 Langfuse。成品接入方式留在根 README 下半部。现在无需跳转。

## 6　独立需求　交接班时，哪些订单还没发货？

主管又提了一个要求。

> “坐席下班前要交接。把我负责、还没发货的单号按升序列出来，告诉我多少张。别把其他坐席的订单放进来，也不用告诉我快递单号。”

### 先跟我补一个小技巧

单笔查询最多一行，交班可以有多行。先用已经写过的查询观察差别。把下面的临时函数追加到同一文件末尾，先看它会返回什么。

```python
def observe_rows():
    with store.connect() as con:
        cursor = con.execute(
            "SELECT status FROM orders WHERE store_id = %s AND code = %s",
            ("N", "D41"),
        )
        rows = cursor.fetchall()
    statuses = [row["status"] for row in rows]
    print(rows, statuses, len(statuses))
```

```powershell
python -c "from lesson01.orders import observe_rows; observe_rows()"
```

看到 `[{'status': '已发货'}] ['已发货'] 1`。把函数里的 `D41` 换成 `Z404` 再运行，看到 `[] [] 0`。`fetchall()` 始终给列表。推导式逐行取字段，`len` 对列表计数。SQL 要求升序时在末尾用 `ORDER BY 列名 ASC`，本章最初看表的命令已经用过排序。

这是已知训练数据的管理员观察，省略了负责人。**现在删掉整个 `observe_rows` 函数**，不能直接把它接到坐席路由上。接下来要自己决定哪些字段可读、哪些条件要同时成立。

### 轮到你交付

保留已写好的查单功能，在 **`lesson01/orders.py`** 继续写。不改表、不读答案目录、不调用成品的订单查询。

- 自己实现 `dispatch(con, a)`。使用传入的连接和已验证的身份。返回字典，`count` 是整数，`codes` 是按单号文本升序排列的字符串列表。只含状态正好为「未发货」的记录。没有记录时仍返回相同结构。
- 自己注册 `GET /api/dispatch`。它不接收订单号，也不接收坐席和门店参数。仿照第三块取得可信身份，仿照第二块打开连接，再调用你自己的函数。
- 先预判 Lin、Mei 和 Yan 的结果。样本中 Lin 有 `A7`，Mei 没有待发货单，Yan 虽然也有 `A7`，但已经在路上。清单里绝不能出现 `D41`。页面里 Lin 的结果应是 `{"count": 1, "codes": ["A7"]}`，空清单应是 `{"count": 0, "codes": []}`。

```powershell
python -m lesson01 shift
```

应看到 `通过 · shift`。检查器会在专用库中临时创建不同的坐席与随机编号，改变发货状态再查。只针对示例单号或只返回空列表都会失败。运行 `python -m lesson01 web`，在页面选择「我的待发货清单」，截一组换人前后的结果。结束后 Ctrl+C，再执行 `python -m lesson01 stop`。它只停止本章环境，保留训练卷。

<details>
<summary>已尝试过，仍卡住时再打开</summary>

先在纸上画出三列，分别写“从谁的身份取值”“从订单表读什么”“还需要什么状态条件”。如果拿到一行而少了第二行，回看 `fetchall`。如果有人没有任务却报错，检查有没有直接读列表第一个元素。若刚发货仍在列表，检查是否真的使用传入的连接。

需要完整对照时再打开 [独立答案目录](../../lesson01/answers/README.md)。先定位自己第一处不同，再关闭答案重写。
</details>

### 怎样算学会

关掉示例，试着向同事做 60 秒交接。说清订单号、身份、连接各从哪里来，为什么查不到和无权用同一回复，发货后为什么清单应该立刻变化。再选一个最容易漏掉的权限条件，举出删掉它会造成的错误结果。岗位评审时，这比背出工具名更能说明你能把需求拆成接口、查询和回归用例。

**试学到此为止。** 反馈最有用的三项是你能独立写到哪一步、第一次不知道下一行写什么的位置、哪一条运行结果与预期不同。只贴脱敏后的代码和报错，不发凭据。
