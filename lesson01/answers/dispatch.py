"""交班清单参考实现。放到 orders.py 时可共用前面已有的导入。"""

from fastapi import Depends

from lesson01.runtime import actor, router, store


def dispatch(con, a):
    rows = con.execute(
        """
        SELECT code
        FROM orders
        WHERE store_id = %s AND assignee = %s AND status = %s
        ORDER BY code ASC
        """,
        (a.store_id, a.user_id, "未发货"),
    ).fetchall()
    codes = [row["code"] for row in rows]
    return {"count": len(codes), "codes": codes}


@router.get("/dispatch")
def list_dispatch(a=Depends(actor)):
    with store.connect() as con:
        return dispatch(con, a)
