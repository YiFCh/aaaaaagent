"""Configuration only. Keys are loaded locally, never stored in source/telemetry."""

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv
from psycopg.conninfo import make_conninfo

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Settings:
    database: str = field(repr=False)
    api_key: str = field(repr=False)
    demo_password: str = field(repr=False)
    seat_passwords: dict[str, str] = field(default_factory=dict, repr=False)
    model: str = "qwen-plus"
    embedding_model: str = "text-embedding-v4"
    base_url: str = "https://dashscope.aliyuncs.com/compatible-mode/v1"
    policies: Path = ROOT / "data" / "policies"
    langfuse_host: str = ""
    langfuse_public_key: str = field(default="", repr=False)
    langfuse_secret_key: str = field(default="", repr=False)

    @classmethod
    def from_env(cls):
        load_dotenv(ROOT / ".env", override=False)
        required = ("DASHSCOPE_API_KEY", "POSTGRES_PASSWORD", "DEMO_PASSWORD")
        missing = [
            k
            for k in required
            if not os.environ.get(k) or os.environ[k].startswith("replace-me")
        ]
        if missing:
            raise RuntimeError("请在 .env 填写: " + ", ".join(missing))
        lf = [
            os.environ.get(k, "")
            for k in ("LANGFUSE_BASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY")
        ]
        if any(lf) and not all(lf):
            raise RuntimeError("Langfuse 配置须完整，或者三项均留空")
        seats = {
            name: os.getenv(name.upper() + "_PASSWORD", "") for name in ("mei", "yan")
        }
        if any(seats.values()) and (
            not all(seats.values())
            or len({*seats.values(), os.environ["DEMO_PASSWORD"]}) != 3
        ):
            raise RuntimeError(
                "独立坐席模式需同时设置 MEI_PASSWORD 和 YAN_PASSWORD，三位密码各不相同"
            )
        return cls(
            seat_passwords={k: v for k, v in seats.items() if v},
            database=make_conninfo(
                host=os.environ.get("DB_HOST", "127.0.0.1"),
                port=os.environ.get("DB_PORT", "55432"),
                dbname=os.environ.get("POSTGRES_DB", "desk"),
                user=os.environ.get("POSTGRES_USER", "desk"),
                password=os.environ["POSTGRES_PASSWORD"],
                connect_timeout=5,
            ),
            api_key=os.environ["DASHSCOPE_API_KEY"],
            demo_password=os.environ["DEMO_PASSWORD"],
            model=os.environ.get("QWEN_CHAT_MODEL", "qwen-plus"),
            embedding_model=os.environ.get("QWEN_EMBEDDING_MODEL", "text-embedding-v4"),
            base_url=os.environ.get(
                "DASHSCOPE_BASE_URL",
                "https://dashscope.aliyuncs.com/compatible-mode/v1",
            ),
            langfuse_host=lf[0],
            langfuse_public_key=lf[1],
            langfuse_secret_key=lf[2],
        )
