"""按行为验收。检查数据与答案文件无依赖，随机记录只在课堂库短暂存在。"""

from contextlib import contextmanager
from uuid import uuid4

from fastapi.testclient import TestClient

from app.auth.identity import Actor
from app.auth.passwords import hash_password
from lesson01.runtime import create_app, store

PASSWORD = "desk01"
DENIED = {"answer": "不可查询该订单。", "denied": True}


def require(ok, message):
    if not ok:
        raise ValueError(message)


@contextmanager
def login(client, user):
    response = client.post("/api/login", json={"user_id": user, "password": PASSWORD})
    require(response.status_code == 200, "课堂坐席登录失败，请检查训练库。")
    headers = {"Authorization": "Bearer " + response.json()["access_token"]}
    try:
        yield headers
    finally:
        client.post("/api/logout", headers=headers)


def demo():
    with TestClient(create_app()) as client:
        for user, code in (
            ("lin", "D41"),
            ("mei", "D41"),
            ("lin", "A7"),
            ("yan", "A7"),
        ):
            with login(client, user) as headers:
                result = client.get("/api/reference/" + code, headers=headers)
                print(user, code, "→", result.json()["answer"])


@contextmanager
def samples():
    """不动原始订单。用真实 FK 生成课本以外的坐席、订单及同号订单。"""
    tag = uuid4().hex[:12]
    a = Actor("u" + tag, "N" + tag)
    peer = Actor("p" + tag, a.store_id)
    other = Actor("v" + tag, "S" + tag)
    codes = sorted({"Q" + str(int(uuid4().hex[:9], 16)) + str(i) for i in range(5)})
    pwd = hash_password(PASSWORD)
    with store.connect() as con:
        for seat in (a, peer, other):
            con.execute(
                "INSERT INTO seats VALUES (%s,%s,%s)",
                (seat.user_id, seat.store_id, pwd),
            )
        for seat, i, status in (
            (a, 3, "未发货"),
            (a, 0, "未发货"),
            (a, 1, "运输中"),
            (peer, 2, "未发货"),
            (other, 0, "已签收"),
            (other, 4, "未发货"),
        ):
            con.execute(
                """INSERT INTO orders (store_id,code,assignee,status,carrier,tracking)
                        VALUES (%s,%s,%s,%s,'内部','不应返回')""",
                (seat.store_id, codes[i], seat.user_id, status),
            )
    try:
        yield a, peer, other, codes
    finally:
        with store.connect() as con:
            con.execute(
                "DELETE FROM orders WHERE store_id IN (%s,%s)",
                (a.store_id, other.store_id),
            )
            con.execute(
                "DELETE FROM seats WHERE store_id IN (%s,%s)",
                (a.store_id, other.store_id),
            )


def check_row(work, a, peer, other, codes):
    require(
        callable(getattr(work, "find_order", None)),
        "请先在 orders.py 写 find_order 并保存。",
    )
    with store.connect() as con:
        find = work.find_order
        for user in ("lin", "mei"):
            row = find(con, Actor(user, "N"), "D41")
            print(user, "D41 →", row)
            expected = {"code": "D41", "status": "已发货"} if user == "lin" else None
            require(row == expected, "检查查询列、绑定值顺序和同店坐席权限。")
        for seat, status in [(a, "未发货"), (other, "已签收")]:
            require(
                find(con, seat, codes[0]) == {"code": codes[0], "status": status},
                "新订单或跨店同号不符。请用参数查库，只取 code、status。",
            )
        # 直接测仓储契约，真实登录无法制造门店和账号不一致的组合。
        for seat in (peer, Actor(a.user_id, other.store_id)):
            require(find(con, seat, codes[0]) is None, "门店和负责人必须同时匹配。")
        require(find(con, a, "Z'404") is None, "未知编号应查不到，使用参数绑定。")


def check_status(work, a, peer, other, codes):
    require(
        callable(getattr(work, "order_status", None)),
        "请在 orders.py 继续写 order_status。",
    )
    for seat, code, expected in [
        (a, codes[1], {"answer": f"{codes[1]}：运输中"}),
        (peer, codes[1], DENIED),
        (other, "Z404", DENIED),
    ]:
        require(
            work.order_status(seat, code) == expected,
            "核对成功回复、统一拒绝和 denied 的布尔类型。",
        )
    print("lin D41 →", work.order_status(Actor("lin", "N"), "D41"))
    print("mei D41 →", work.order_status(Actor("mei", "N"), "D41"))


def check_http(a, peer, other, codes):
    with TestClient(create_app()) as client:
        require(
            client.get("/api/orders/D41").status_code == 401,
            "确认路径是 /api/orders/{code}，且匿名请求返回 401。",
        )
        for seat, code, expected in [
            (a, codes[1].lower(), {"answer": f"{codes[1]}：运输中"}),
            (peer, codes[1], DENIED),
            (a, "Z404", DENIED),
            (other, codes[0], {"answer": f"{codes[0]}：已签收"}),
        ]:
            with login(client, seat.user_id) as headers:
                r = client.get(
                    "/api/orders/" + code,
                    headers=headers,
                    params={"user_id": a.user_id, "store_id": a.store_id},
                )
                require(
                    r.status_code == 200 and r.json() == expected,
                    "检查订单号转大写、返回结构和身份来源，查询参数不应改变身份。",
                )
        require(
            client.get("/api/orders/D41", headers=headers).status_code == 401,
            "退出后旧凭据不可继续使用。",
        )
    print("GET /api/orders/{code} → 已检查匿名、换人、同号、伪造身份参数和退出")


def check_shift(work, a, peer, other, codes):
    require(callable(getattr(work, "dispatch", None)), "请先实现清单函数 dispatch。")
    with TestClient(create_app()) as client, store.connect() as con:
        path = "/api/dispatch"
        require(client.get(path).status_code == 401, "检查清单路由和未登录访问。")
        for seat, items in [
            (a, [codes[0], codes[3]]),
            (peer, [codes[2]]),
            (other, [codes[4]]),
            (Actor("mei", "N"), []),
        ]:
            expected = {"count": len(items), "codes": items}
            result = work.dispatch(con, seat)
            require(
                isinstance(result, dict) and set(result) == {"count", "codes"},
                "dispatch 应返回只有 count 和 codes 的字典。",
            )
            found = result["codes"]
            require(
                isinstance(found, list) and all(isinstance(x, str) for x in found),
                "codes 要放字符串列表，注意 fetchall 返回的是多行字典。",
            )
            require(
                type(result["count"]) is int and result["count"] == len(found),
                "count 应是本次清单的实际条数。",
            )
            require(
                all(x in codes for x in found),
                "换一批订单后返回了无关单号，请从传入连接查询。",
            )
            require(codes[1] not in found, "混入运输中的订单，请核对状态条件。")
            require(
                sorted(found) == items, "清单多单或漏单，检查负责人、门店和空清单处理。"
            )
            require(found == items, "单号正确，但文本排序与要求不符。")
            with login(client, seat.user_id) as headers:
                r = client.get(
                    path,
                    headers=headers,
                    params={"user_id": a.user_id, "store_id": a.store_id},
                )
                require(
                    r.status_code == 200 and r.json() == expected,
                    "HTTP 返回与清单要求不符，请核对身份和返回值。",
                )
        require(
            work.dispatch(con, Actor(a.user_id, other.store_id))
            == {"count": 0, "codes": []},
            "仓储检查发现门店不匹配时仍然返回了数据。",
        )
        # 在同一事务内改变状态再查，验证使用传入的连接，退出前回滚。
        con.execute("UPDATE orders SET status='已发货' WHERE assignee=%s", (a.user_id,))
        require(
            work.dispatch(con, a) == {"count": 0, "codes": []},
            "发货后清单应即时更新。请使用传入的 con。",
        )
        con.rollback()
    print("GET /api/dispatch → 已检查动态清单、空列表、状态变更和权限")


def check(stage, work):
    with samples() as data:
        check_row(work, *data)
        if stage != "row":
            check_status(work, *data)
        if stage in ("check", "shift"):
            check_http(*data)
        if stage == "shift":
            check_shift(work, *data)
    print(f"通过 · {stage}")
