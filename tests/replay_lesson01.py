"""维护者在根目录运行 python tests/replay_lesson01.py。只在临时副本写代码。"""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def replay(folder):
    for name in ("app", "lesson01"):
        shutil.copytree(
            ROOT / name,
            folder / name,
            ignore=shutil.ignore_patterns("__pycache__", ".env*"),
        )
    target = folder / "lesson01/orders.py"
    target.write_text("", encoding="utf-8")
    lesson = (ROOT / "docs/lesson01/README.md").read_text(encoding="utf-8")
    row, service, route, observe = re.findall(r"```python\n(.*?)```", lesson, re.S)
    guided = "\n\n".join([row, service, route])
    answers = folder / "lesson01/answers"
    shift = (answers / "dispatch.py").read_text(encoding="utf-8")
    completed = (answers / "guided.py").read_text(encoding="utf-8") + "\n" + shift
    # 确保检查器不能靠导入参考答案完成测试。
    answers.rename(folder / "closed")

    def run(stage, code, reject=None):
        target.write_text(code, encoding="utf-8")
        args = ["-m", "lesson01", stage]
        if stage == "observe":
            args = ["-c", "from lesson01.orders import observe_rows; observe_rows()"]
        r = subprocess.run(
            [sys.executable, *args],
            cwd=folder,
            env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1", PYTHONUTF8="1"),
            capture_output=True,
            encoding="utf-8",
            timeout=120,
        )
        output = r.stdout + r.stderr
        if reject:
            assert r.returncode != 0 and "未通过" in output and reject in output, output
            print("如期拒绝", stage, reject)
        else:
            assert r.returncode == 0, output
            print(stage, r.stdout.strip().splitlines()[-1])
        return output

    assert "yan A7 → A7：运输中" in run("start", "")
    run("row", "", "find_order")
    assert "mei D41 → None" in run("row", row)
    run("service", row + "\n" + service)
    run("check", guided)
    assert "['已发货'] 1" in run("observe", guided + "\n" + observe)
    assert "[] [] 0" in run("observe", guided + "\n" + observe.replace("D41", "Z404"))
    run("shift", guided, "清单函数")
    run("shift", guided + "\n" + shift)
    run("shift", completed)
    run(
        "row", row.replace("store_id = %s AND ", "").replace("a.store_id, ", ""), "门店"
    )
    run("row", row.replace("assignee = %s AND ", "").replace("a.user_id, ", ""), "同店")
    run(
        "shift",
        guided
        + '\ndef dispatch(con,a): return {"count":1,"codes":["A7"]}\n'
        + shift[shift.index("@router.get") :],
        "无关单号",
    )
    run("shift", completed.replace("status = %s", "status <> %s"), "状态条件")
    run(
        "shift",
        completed.replace("ORDER BY code ASC", "ORDER BY code DESC"),
        "文本排序",
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as name:
        replay(Path(name))
