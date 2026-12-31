"""在项目根目录运行 python -m lesson01 start。"""

import argparse
import subprocess
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "stage", choices=["start", "row", "service", "check", "shift", "web", "stop"]
    )
    stage = parser.parse_args().stage
    if stage in ("start", "stop"):
        args = ["up", "-d", "--wait", "db"] if stage == "start" else ["down"]
        subprocess.run(
            [
                "docker",
                "compose",
                "-f",
                str(Path(__file__).with_name("compose.yaml")),
                *args,
            ],
            check=True,
        )
        if stage == "stop":
            return
    from lesson01 import checks, runtime

    if stage == "start":
        runtime.store.init(checks.PASSWORD)
        checks.demo()
        return

    from lesson01 import orders

    if stage == "web":
        import uvicorn

        uvicorn.run(runtime.create_app(), host="127.0.0.1", port=8011)
    else:
        checks.check(stage, orders)


if __name__ == "__main__":
    import traceback

    try:
        main()
    except (FileNotFoundError, subprocess.CalledProcessError):
        raise SystemExit(
            "请启动 Docker Desktop，检查 55431 端口及上方镜像下载信息。"
        ) from None
    except ModuleNotFoundError as exc:
        raise SystemExit(f"缺少 {exc.name}，请核对当前解释器和第一章依赖。") from None
    except Exception as exc:
        lines = [
            f.lineno
            for f in traceback.extract_tb(exc.__traceback__)
            if Path(f.filename).name == "orders.py"
        ]
        hint = f"orders.py 第 {lines[-1]} 行" if lines else "请检查 orders.py 和训练库"
        if type(exc).__name__ == "OperationalError":
            hint = "请先运行 python -m lesson01 start"
        raise SystemExit(f"未通过 · {hint}\n{type(exc).__name__}: {exc}") from None
