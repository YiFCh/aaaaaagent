from fastapi import Depends

from lesson01.runtime import actor, router, store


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


def order_status(a, code):
    with store.connect() as con:
        row = find_order(con, a, code)

    if row is None:
        return {"answer": "不可查询该订单。", "denied": True}
    return {"answer": f"{code}：{row['status']}"}


@router.get("/orders/{code}")
def order(code: str, a=Depends(actor)):
    return order_status(a, code.upper())
