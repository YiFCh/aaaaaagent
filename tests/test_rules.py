from datetime import datetime, timedelta, timezone

import pytest

from app.agents.planner import Plan, validate_plan
from app.services.rules import decision


@pytest.mark.parametrize(
    "hours,status,expected",
    [
        (71, "运输中", False),
        (72, "已发货", False),
        (72.001, "已发货", True),
        (80, "已签收", False),
        (80, "未发货", False),
        (-1, "已发货", False),
        (99, "运输中", False),
        (None, "已发货", True),
    ],
)
def test_threshold(hours, status, expected):
    now = datetime.now(timezone.utc)
    row = dict(
        as_of=now,
        status=status,
        shipped_at=now - timedelta(hours=96),
        last_update_at=now - timedelta(hours=hours) if hours is not None else None,
    )
    assert decision(row, "物流异常")[0] is expected
    row["shipped_at"] = None
    assert not decision(row, "物流异常")[0]


@pytest.mark.parametrize(
    "description,expected",
    [
        ("没有破损", None),
        ("并无破损", None),
        ("商品未破碎", None),
        ("不确定是否破损", None),
        ("可能破损", None),
        ("说是破损，但核实商品完好", None),
        ("商品破损，也有退款纠纷", None),
        ("没有退款争议", None),
        ("并非物流异常", None),
        ("物流没有更新，后来已恢复正常", None),
        ("商品确实破损", "商品破损"),
        ("物流没有更新", "物流异常"),
        ("物流一直未更新", "物流异常"),
        ("为什么一直没有物流更新", "物流异常"),
    ],
)
def test_ticket_issue_requires_affirmation(description, expected):
    plan = Plan(intent="ticket", order_code="H20")
    result = validate_plan(plan, f"H20{description}，帮我开工单")
    assert result.issue == expected


@pytest.mark.parametrize(
    "reply,expected",
    [
        ("订单号是H20", "商品破损"),
        ("H20，没有破损", None),
        ("H20，商品完好", None),
        ("H20，刚才说错了", None),
        ("H20，退款争议", None),
    ],
)
def test_resume_does_not_reinstate_disputed_issue(reply, expected):
    previous = Plan(intent="ticket", issue="商品破损")
    result = validate_plan(Plan(intent="status", order_code="H20"), reply, previous)
    assert result.issue == expected
