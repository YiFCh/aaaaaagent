"""Rules for the fictional chain. Only a reviewed policy revision may enable a draft."""

from datetime import timedelta, timezone
from hashlib import sha256

# Publish matching Markdown and tests together whenever changing the time threshold.
POLICIES = {
    "物流异常": (
        "logistics-v2.md#1",
        "物流延误政策 v2：仅已发货或运输中的订单，自最后一次物流更新（无记录则自发货）起严格超过 72 小时未更新，可申请物流异常工单。已签收、未发货、时间异常均不适用。需人工核实原因，不承诺赔付。",
    ),
    "商品破损": (
        "logistics-v2.md#2",
        "破损政策 v2：已签收商品破损可申请人工核实工单，坐席需收集商品和外包装照片，不得直接认定责任。",
    ),
    "退款争议": (
        "returns-v1.md#2",
        "退款政策 v1：仓库验收通过后发起退款，预计 3 至 5 个工作日到账。涉及争议时创建售后工单，人工审核。",
    ),
}


def policy_key(issue):
    source, text = POLICIES[issue]
    return source, sha256(text.encode()).hexdigest()


def display(value):
    return (
        value.astimezone(timezone(timedelta(hours=8))).isoformat(timespec="minutes")
        if value
        else "无记录"
    )


def logistics_facts(row):
    return (
        f"{row['code']}：{row['status']}；承运方：{row['carrier']}；运单：{row['tracking']}。"
        f"发货 {display(row['shipped_at'])}，最后物流更新 {display(row['last_update_at'])}。"
    )


def decision(row, issue):
    """以数据库时钟判断；首次审核与提交锁定订单后复核使用同一逻辑。"""
    if issue == "商品破损":
        return row["status"] == "已签收", "破损申请要求已签收，请收集商品及外包装照片。"
    if issue == "退款争议":
        return True, "争议需人工核实，不能承诺退款。"
    if issue != "物流异常" or row["status"] not in {"已发货", "运输中"}:
        return False, "该状态不适用物流延误政策。"
    shipped, now = row["shipped_at"], row["as_of"]
    latest = row["last_update_at"] or shipped
    if not shipped or not shipped <= latest <= now:
        return False, "发货时间缺失或时间异常，请人工核实。"
    elapsed = now - latest
    ok = elapsed > timedelta(hours=72)
    return ok, (
        f"截至 {display(now)}，距{'末次更新' if row['last_update_at'] else '发货'}约 "
        f"{elapsed.total_seconds() / 3600:.2f} 小时，{'已超过' if ok else '未超过'} 72 小时。"
        "记录无法证明停滞原因，请联系承运方核实。"
    )


def incident(row, issue):
    # One logistics incident per shipment/update, one dispute of each other type per order.
    values = [issue, row["tracking"], row["status"]]
    for key in ("shipped_at", "last_update_at"):
        values.append(str(row[key].timestamp()) if row[key] else "")
    return (
        sha256("|".join(values).encode()).hexdigest() if issue == "物流异常" else issue
    )
