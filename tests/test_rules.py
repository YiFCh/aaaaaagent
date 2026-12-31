from datetime import datetime, timedelta, timezone

import pytest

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
