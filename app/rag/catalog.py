"""Local reviewed corpus defines exactly which passages may be returned."""

import hashlib


def chunks(directory):
    result = {}
    for p in sorted(directory.glob("*.md")):
        for i, text in enumerate(p.read_text(encoding="utf-8").split("\n\n"), 1):
            if text.strip():
                if len(text) > 2500:
                    raise ValueError(f"请将 {p.name} 的段落拆成不超过 2500 字")
                result[f"{p.name}#{i}"] = text.strip()
    if not result:
        raise ValueError("没有待索引政策，拒绝清空数据库")
    return result


def manifest(directory, model):
    return {
        k: (hashlib.sha256(v.encode()).hexdigest(), model)
        for k, v in chunks(directory).items()
    }
