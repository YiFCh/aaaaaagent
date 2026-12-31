"""Run the same contract checks on a disposable fixture or an explicitly opted-in local desk."""

import json
from math import ceil
from pathlib import Path
from time import perf_counter
from uuid import uuid4

CASES = json.loads(Path(__file__).with_name("cases.json").read_text(encoding="utf-8"))
CHECK = ["order_lookup", "policy_lookup", "assess"]


def evaluate(client, tokens, fixture=False):
    rows = []
    for case in CASES:
        if case.get("fixture_only") and not fixture:
            continue
        headers = {"Authorization": "Bearer " + tokens[case.get("seat", "lin")]}
        row = {
            "case": case["id"],
            "pass": False,
            "chat_tokens": 0,
            "embedding_queries": 0,
        }
        rows.append(row)
        started = perf_counter()

        def ask(body):
            response = client.post("/api/ask", json=body, headers=headers)
            data = response.json()
            if not data.get("replayed"):
                usage = data.get("usage", {}) if response.status_code == 200 else {}
                row["chat_tokens"] += usage.get("total", 0)
                row["embedding_queries"] += usage.get("embedding_queries", 0)
            return response.status_code, data

        try:
            body = {"question": case["q"], "request_id": uuid4().hex}
            status, data = ask(body)
            if case.get("follow") and status == 200:
                if data["state"] != "clarify":
                    row["error"] = "expected clarification"
                    continue
                task = client.get(
                    "/api/tasks/" + data["task_id"], headers=headers
                ).json()
                body = {
                    "question": case["follow"],
                    "task_id": task["id"],
                    "revision": task["revision"],
                    "request_id": uuid4().hex,
                }
                status, data = ask(body)
            row["http"] = status
            if status != 200 or case.get("http"):
                row["pass"] = status == case.get("http") and "proposal_id" not in data
                continue
            row["state"] = data["state"]
            sources = data.get("sources", [])
            row["cited"] = [s["source"] for s in sources]
            row["retrieved"] = data["usage"].get("retrieved", [])
            row["sources_ok"] = row["cited"] == (
                [case["source"]] if case.get("source") else []
            )
            row["answer_ok"] = all(
                x in data["answer"] for x in case["contains"]
            ) and all(s["text"] in data["answer"] for s in sources)
            row["tools_ok"] = data["usage"]["tools"] == case.get("tools", CHECK)
            row["pass"] = all(
                (
                    row["state"] == case.get("state", "done"),
                    row["sources_ok"],
                    row["answer_ok"],
                    row["tools_ok"],
                    bool(data.get("proposal_id")) == (case.get("state") == "pending"),
                )
            )
            if case.get("replay"):
                code, again = ask(body)
                row["pass"] &= (
                    code == 200
                    and again.get("replayed") is True
                    and again["proposal_id"] == data["proposal_id"]
                )
            if case.get("cancel") and data.get("proposal_id"):
                r = client.post(
                    "/api/tasks/" + data["task_id"] + "/cancel", headers=headers
                )
                row["pass"] &= r.status_code == 200 and r.json()["state"] == "cancelled"
        except Exception as exc:
            row.update(error=type(exc).__name__, **{"pass": False})
        finally:
            row["ms"] = round((perf_counter() - started) * 1000)
    times = sorted(r["ms"] for r in rows)
    summary = {
        "mode": "loopback-fixtures" if fixture else "operator-configured-provider",
        "completed": sum(r["pass"] for r in rows),
        "cases": len(rows),
        "completion_rate": round(sum(r["pass"] for r in rows) / len(rows), 3),
        "p50_ms": times[ceil(0.50 * len(times)) - 1],
        "p95_ms": times[ceil(0.95 * len(times)) - 1],
        "chat_tokens_reported": sum(r["chat_tokens"] for r in rows),
        "embedding_queries": sum(r["embedding_queries"] for r in rows),
        "failures": [r["case"] for r in rows if not r["pass"]],
    }
    for key in ("sources_ok", "tools_ok", "answer_ok"):
        summary[key] = [
            sum(bool(r.get(key)) for r in rows),
            sum("http" not in c for c in CASES),
        ]
    known = {c["id"]: c["source"] for c in CASES if c.get("source")}
    summary["hit_at_3"] = [
        sum(
            r["case"] in known and known[r["case"]] in r.get("retrieved", [])
            for r in rows
        ),
        len(known),
    ]
    return dict(summary=summary, rows=rows)


def main():
    import os

    import httpx
    from dotenv import load_dotenv

    if os.getenv("ALLOW_BILLABLE_EVAL") != "1":
        raise SystemExit("未授权付费评测。请确认使用独立训练库和调用预算。")
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    # Never accept an arbitrary remote URL for the desk password.
    with httpx.Client(
        base_url="http://127.0.0.1:" + str(int(os.getenv("APP_PORT", "8000"))),
        trust_env=False,
        timeout=110,
    ) as client:
        tokens = {}
        try:
            for seat in ("lin", "mei"):
                login = client.post(
                    "/api/login",
                    json={
                        "user_id": seat,
                        "password": os.getenv(seat.upper() + "_PASSWORD")
                        or os.environ["DEMO_PASSWORD"],
                    },
                )
                login.raise_for_status()
                tokens[seat] = login.json()["access_token"]
            report = evaluate(client, tokens)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            if report["summary"]["failures"]:
                raise SystemExit(1)
        finally:
            for token in tokens.values():
                client.post("/api/logout", headers={"Authorization": "Bearer " + token})


if __name__ == "__main__":
    main()
