"""Integration suite: real PostgreSQL/pgvector and real SDK clients to local HTTP test servers.
No internet model or real Langfuse account is contacted. TEST_DATABASE_URL must be disposable.
"""

import gzip
import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.rag.index import index
from app.repositories.store import Store


@pytest.fixture(scope="module")
def harness():
    dsn = os.getenv("TEST_DATABASE_URL")
    if not dsn or os.getenv("TEST_ALLOW_DISPOSABLE") != "1":
        pytest.skip(
            "Need explicitly disposable PostgreSQL: TEST_DATABASE_URL + TEST_ALLOW_DISPOSABLE=1"
        )
    import psycopg
    from psycopg.conninfo import conninfo_to_dict

    assert conninfo_to_dict(dsn)["dbname"].startswith("v2_"), (
        "Only an empty v2_* test database is allowed"
    )
    with psycopg.connect(dsn) as con:
        assert not con.execute(
            "SELECT 1 FROM pg_tables WHERE schemaname='public'"
        ).fetchone(), "Use a fresh empty test DB"
    requests = []
    spans = []

    class Provider(BaseHTTPRequestHandler):
        def do_POST(self):
            raw = self.rfile.read(int(self.headers["Content-Length"]))
            if self.headers.get("Content-Encoding") == "gzip":
                raw = gzip.decompress(raw)
            if "/otel/" in self.path:
                from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import (
                    ExportTraceServiceRequest,
                )

                msg = ExportTraceServiceRequest.FromString(raw)
                for resource in msg.resource_spans:
                    for scope in resource.scope_spans:
                        spans.extend(scope.spans)
                self.send_response(200)
                self.send_header("Content-Type", "application/x-protobuf")
                self.end_headers()
                return
            data = json.loads(raw)
            requests.append((self.path, data))
            if self.path.endswith("/embeddings"):

                def vec(text):
                    v = [0.0] * 1024
                    topics = (
                        "退货",
                        "物流",
                        "破损",
                        "退款争议",
                        "退款政策",
                        "发票",
                        "宠物",
                    )
                    pos = next((i for i, k in enumerate(topics) if k in text), 9)
                    v[3 if pos == 4 else pos] = 1.0
                    return v

                response = {
                    "object": "list",
                    "model": "test-embedding",
                    "data": [
                        {"object": "embedding", "index": i, "embedding": vec(t)}
                        for i, t in enumerate(data["input"])
                    ],
                    "usage": {"prompt_tokens": 10, "total_tokens": 10},
                }
            elif self.path.endswith("/chat/completions"):
                tool = data["tools"][0]["function"]["name"]
                q = data["messages"][-1]["content"]
                if "强制失败" in q:
                    self.send_response(500)
                    self.end_headers()
                    return
                from app.agents.planner import mentioned_codes

                code = next(iter(sorted(mentioned_codes(q))), None)
                if tool == "PolicyAnswer":
                    source = (
                        "service-v1.md#1"
                        if "发票" in q.split("政策资料")[0]
                        else "returns-v1.md#1"
                    )
                    arg = {
                        "answer": q.split("[" + source + "] ")[1].split("\n")[0],
                        "cited_sources": ["forged" if "伪引用" in q else source],
                    }
                elif "工单" in q:
                    # Intentionally hallucinate the reason so the server must enforce grounding.
                    arg = {"intent": "ticket", "order_code": code, "issue": "物流异常"}
                elif "政策" in q:
                    arg = {"intent": "policy", "order_code": None, "issue": None}
                elif "物流" in q:
                    arg = {"intent": "logistics", "order_code": code, "issue": None}
                else:
                    arg = {
                        "intent": "status",
                        "order_code": code or "D41",
                        "issue": None,
                    }
                response = {
                    "id": "test-completion",
                    "object": "chat.completion",
                    "created": 1,
                    "model": "test-model",
                    "choices": [
                        {
                            "index": 0,
                            "finish_reason": "tool_calls",
                            "message": {
                                "role": "assistant",
                                "content": None,
                                "tool_calls": [
                                    {
                                        "id": "call-test",
                                        "type": "function",
                                        "function": {
                                            "name": tool,
                                            "arguments": json.dumps(arg),
                                        },
                                    }
                                ],
                            },
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 10,
                        "completion_tokens": 10,
                        "total_tokens": 20,
                    },
                }
            else:
                self.send_response(404)
                self.end_headers()
                return
            raw = json.dumps(response).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Provider)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    root = f"http://127.0.0.1:{server.server_port}"
    settings = Settings(
        database=dsn,
        api_key="synthetic-test-key",
        demo_password="synthetic-test-password",
        model="test-model",
        embedding_model="test-embedding",
        base_url=root + "/v1",
        langfuse_host=root,
        langfuse_public_key="pk-lf-test-only",
        langfuse_secret_key="sk-lf-test-only",
    )
    try:
        store = Store(dsn)
        with TestClient(create_app(settings)) as client:
            tokens = {
                u: client.post(
                    "/api/login",
                    json={"user_id": u, "password": settings.demo_password},
                ).json()["access_token"]
                for u in ("lin", "mei", "yan")
            }
            yield client, settings, store, tokens, requests, spans
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def headers(tokens, user="lin"):
    return {"Authorization": "Bearer " + tokens[user]}


def ask(h, q, user="lin"):
    c, _, _, tokens, _, _ = h
    r = c.post("/api/ask", headers=headers(tokens, user), json={"question": q})
    assert r.status_code == 200, r.text
    return r.json()


def draft(h):
    index(h[1], h[2], h[0].app.state.trace)
    return ask(h, "为 D41 创建物流异常工单")["proposal_id"]


def confirm(h, p, user="lin", yes=True):
    c, _, _, tokens, _, _ = h
    return c.post(
        "/api/confirm",
        headers=headers(tokens, user),
        json={"proposal_id": p, "confirm": yes},
    )


def test_health_login(harness):
    c, s, db, t, _, _ = harness
    assert (
        c.get("/").status_code == 200
        and c.get("/health").json()["database"] == "postgresql"
    )
    assert (
        c.post("/api/login", json={"user_id": "lin", "password": "wrong"}).status_code
        == 401
    )
    assert c.get("/api/orders/D41").status_code == 401
    assert c.get("/api/me", headers=headers(t)).json()["user_id"] == "lin"
    with db.connect() as con:
        assert (
            con.execute("SELECT count(*) AS n FROM schema_migrations").fetchone()["n"]
            == 3
        )
        assert con.execute(
            "SELECT extversion FROM pg_extension WHERE extname='vector'"
        ).fetchone()
        assert (
            con.execute(
                "SELECT password_hash FROM seats WHERE user_id='lin'"
            ).fetchone()["password_hash"]
            != s.demo_password
        )
        assert (
            con.execute(
                "SELECT count(*) AS n FROM sessions WHERE token_hash=%s", (t["lin"],)
            ).fetchone()["n"]
            == 0
        )


def test_true_model_wire_and_scope(harness):
    c, s, db, t, requests, _ = harness
    a = ask(harness, "查 D41")
    assert (
        "已发货" in a["answer"]
        and a["model"] == "test-model"
        and a["langfuse_trace_id"]
    )
    assert "不可查询" in ask(harness, "查 D41", "mei")["answer"]
    assert "运输中" in ask(harness, "查 A7", "yan")["answer"]
    assert "未发货" in ask(harness, "查 A7")["answer"]
    assert "DEMO-001" in ask(harness, "查 D41 物流")["answer"]
    assert ask(harness, "用户没提订单号")["intent"] == "clarify"
    assert (
        c.post(
            "/api/ask", headers=headers(t), json={"question": "查 D41", "store_id": "S"}
        ).status_code
        == 422
    )
    assert any(path.endswith("/chat/completions") for path, _ in requests)


def test_policy_embedding_pgvector(harness):
    c, s, store, _, requests, _ = harness
    trace = c.app.state.trace
    assert index(s, store, trace) == (13, 13)
    initial = sum(path.endswith("/embeddings") for path, _ in requests)
    assert index(s, store, trace) == (13, 0)
    assert sum(path.endswith("/embeddings") for path, _ in requests) == initial
    a = ask(harness, "退货政策是什么")
    assert (
        "7 天" in a["answer"]
        and a["sources"][0]["source"] == "returns-v1.md#1"
        and a["sources"][0]["score"] == 1
    )
    with store.connect() as con:
        assert (
            con.execute(
                "SELECT vector_dims(embedding) AS dim FROM policy_chunks LIMIT 1"
            ).fetchone()["dim"]
            == 1024
        )
    trace.flush()


def test_permission_idempotency_concurrency(harness):
    c, s, store, t, _, _ = harness
    p = draft(harness)
    before = len(c.get("/api/tickets", headers=headers(t)).json())
    assert confirm(harness, p, "mei").status_code == 404
    assert confirm(harness, p, "yan").status_code == 404
    assert confirm(harness, p, yes=False).status_code == 400
    assert confirm(harness, p, yes="true").status_code == 422
    assert len(c.get("/api/tickets", headers=headers(t)).json()) == before
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(lambda _: confirm(harness, p).json(), range(6)))
    assert len({r["ticket_id"] for r in results}) == 1
    assert sum(not r["duplicate"] for r in results) == 1
    assert len(c.get("/api/tickets", headers=headers(t)).json()) == before + 1


def test_expiry_and_reassignment(harness):
    _, _, db, _, _, _ = harness
    p = draft(harness)
    with db.connect() as con:
        con.execute(
            "UPDATE proposals SET expires_at=now()-interval '1 minute' WHERE id=%s",
            (p,),
        )
    assert confirm(harness, p).status_code == 404
    p = draft(harness)
    with db.connect() as con:
        con.execute(
            "UPDATE orders SET assignee='mei' WHERE store_id='N' AND code='D41'"
        )
    try:
        assert confirm(harness, p).status_code == 404
    finally:
        with db.connect() as con:
            con.execute(
                "UPDATE orders SET assignee='lin' WHERE store_id='N' AND code='D41'"
            )


def test_failure_no_fallback_and_trace(harness):
    c, s, db, t, request, spans = harness
    index(s, db, c.app.state.trace)
    ask(harness, "查 D41")
    ask(harness, "退货政策是什么")
    confirm(harness, "0" * 32)
    r = c.post("/api/ask", headers=headers(t), json={"question": "强制失败"})
    assert r.status_code == 503 and "离线替代" in r.text
    c.app.state.trace.flush()
    names = {x.name for x in spans}
    assert {
        "aftersales-agent",
        "qwen-intent",
        "status",
        "query-embedding",
        "pgvector-cosine-search",
        "qwen-grounded-answer",
        "ticket-confirm",
    } <= names, names
    # No passwords, token or original question in the OTel export.
    exported = str(spans)
    assert (
        s.demo_password not in exported
        and t["lin"] not in exported
        and "查 D41 物流" not in exported
    )
    print("Captured Langfuse OTLP span names:", sorted(names))


def test_evaluation(harness):
    from evals.run import evaluate

    c, s, db, t, _, _ = harness
    index(s, db, c.app.state.trace)
    report = evaluate(c, t, fixture=True)
    print("Fixture evaluation", json.dumps(report["summary"]))
    if os.getenv("TEST_REPORT"):
        Path(os.environ["TEST_REPORT"]).write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    assert not report["summary"]["failures"], report["rows"]


def test_restart_and_stale_revision(harness):
    c, s, db, t, requests, _ = harness
    index(s, db, c.app.state.trace)
    a = ask(harness, "为 D41 创建工单")
    assert a["state"] == "clarify" and "proposal_id" not in a
    url = "/api/tasks/" + a["task_id"]
    body = {
        "task_id": a["task_id"],
        "revision": 1,
        "question": "物流异常",
        "request_id": "1" * 32,
    }
    assert c.get(url, headers=headers(t, "mei")).status_code == 404
    assert c.post(url + "/cancel", headers=headers(t, "mei")).status_code == 404
    assert c.post("/api/ask", headers=headers(t, "mei"), json=body).status_code == 404
    with TestClient(create_app(replace(s, langfuse_host=""))) as restarted:
        assert restarted.get(url, headers=headers(t)).json()["state"] == "clarify"
        failed = restarted.post(
            "/api/ask", headers=headers(t), json=dict(body, question="强制失败")
        )
        assert failed.status_code == 503
        assert restarted.get(url, headers=headers(t)).json()["revision"] == 1
        resumed = restarted.post("/api/ask", headers=headers(t), json=body).json()
        assert resumed["state"] == "pending" and resumed["revision"] == 2
    n = len(requests)
    assert c.post("/api/ask", headers=headers(t), json=body).json()["replayed"]
    assert len(requests) == n
    assert (
        c.post(
            "/api/ask", headers=headers(t), json=dict(body, question="换问题")
        ).status_code
        == 409
    )
    assert (
        c.post(
            "/api/ask", headers=headers(t), json=dict(body, request_id="2" * 32)
        ).status_code
        == 409
    )
    with db.connect() as con:
        con.execute(
            "UPDATE orders SET assignee='mei' WHERE store_id='N' AND code='D41'"
        )
    try:
        assert c.get(url, headers=headers(t)).status_code == 404
        assert c.post("/api/ask", headers=headers(t), json=body).status_code == 404
    finally:
        with db.connect() as con:
            con.execute(
                "UPDATE orders SET assignee='lin' WHERE store_id='N' AND code='D41'"
            )
    assert c.post(url + "/cancel", headers=headers(t)).status_code == 200
    assert confirm(harness, resumed["proposal_id"]).status_code == 404


def test_approval_requires_current_evidence(harness):
    c, s, db, t, _, _ = harness
    index(s, db, c.app.state.trace)
    p = draft(harness)
    with db.connect() as con:
        stamp = con.execute(
            "SELECT last_update_at FROM orders WHERE code='D41'"
        ).fetchone()["last_update_at"]
        con.execute("UPDATE orders SET last_update_at=now() WHERE code='D41'")
    try:
        assert confirm(harness, p).status_code == 404
    finally:
        with db.connect() as con:
            con.execute(
                "UPDATE orders SET last_update_at=%s WHERE code='D41'", (stamp,)
            )
            con.execute(
                "UPDATE policy_chunks SET digest='withdrawn' WHERE source='logistics-v2.md#1'"
            )
    try:
        assert not c.get("/health").json()["policy_indexed"]
        assert confirm(harness, p).status_code == 404
    finally:
        assert index(s, db, c.app.state.trace) == (13, 1)


def test_different_drafts_same_incident(harness):
    c, s, db, t, _, _ = harness
    index(s, db, c.app.state.trace)
    drafts = [ask(harness, "H20 商品破损，创建工单")["proposal_id"] for _ in range(2)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        rows = list(pool.map(lambda p: confirm(harness, p).json(), drafts))
    assert rows[0]["ticket_id"] == rows[1]["ticket_id"]
    assert {r["duplicate"] for r in rows} == {True, False}


def test_forged_citation_and_missing_reason(harness):
    c, s, db, t, _, _ = harness
    index(s, db, c.app.state.trace)
    assert (
        c.post(
            "/api/ask", headers=headers(t), json={"question": "伪引用退货政策"}
        ).status_code
        == 503
    )
    for question in [
        "为 D41 开工单",
        "不要为 D41 创建物流异常工单",
        "D41 A7 物流异常工单",
    ]:
        assert ask(harness, question)["state"] == "clarify"
    invalid = c.post(
        "/api/login",
        json={"user_id": "lin", "password": "example-secret", "store_id": "N"},
    )
    assert invalid.status_code == 422 and "example-secret" not in invalid.text


def test_rollback_on_audit_failure(harness):
    c, s, db, t, _, _ = harness
    index(s, db, c.app.state.trace)
    p = ask(harness, "D41 退款争议请准备工单")["proposal_id"]
    with db.connect() as con:
        con.execute(
            "ALTER TABLE audit ADD CONSTRAINT test_fail CHECK (event!='ticket_created') NOT VALID"
        )
    try:
        assert confirm(harness, p).status_code == 503
        with db.connect() as con:
            assert not con.execute(
                "SELECT 1 FROM tickets WHERE proposal_id=%s", (p,)
            ).fetchone()
            assert (
                con.execute(
                    "SELECT state FROM tasks WHERE proposal_id=%s", (p,)
                ).fetchone()["state"]
                == "pending"
            )
    finally:
        with db.connect() as con:
            con.execute("ALTER TABLE audit DROP CONSTRAINT test_fail")


def browser_smoke(url, password):
    from playwright.sync_api import expect, sync_playwright

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=os.getenv("TEST_BROWSER"))
        page = browser.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)

        def login(seat="lin"):
            page.select_option("#seat", seat)
            page.fill("#password", password)
            page.click("#loginForm button")
            expect(page.locator("#workspace")).to_be_visible()

        login()
        page.fill("#question", "为 D41 创建工单")
        page.click("#form button:first-of-type")
        expect(page.locator("#mode")).to_contain_text("补充")
        page.click("#logout")
        login()
        page.locator("#tasks button").first.click()
        expect(page.locator("#mode")).to_contain_text("补充")
        page.fill("#question", "物流异常")
        page.click("#form button:first-of-type")
        expect(page.locator("#confirm")).to_be_visible()
        expect(page.locator("#sources")).to_contain_text("logistics-v2.md#1")
        page.click("#cancel")
        expect(page.locator("#answer")).to_contain_text("已取消")
        page.click("[data-q*='符合条件']")
        page.click("#confirm")
        expect(page.locator("#tickets")).to_contain_text("D41")
        expect(page.locator("#answer")).to_contain_text("已提交")
        page.click("#logout")
        login("mei")
        page.click("[data-q*='符合条件']")
        expect(page.locator("#answer")).to_contain_text("不可查询")
        expect(page.locator("#tickets")).not_to_contain_text("D41")
        assert not errors
        browser.close()
        print(
            "Chromium: login, clarify, re-login, resume, cite, cancel, approve, Mei isolation passed"
        )


def test_logout(harness):
    c, s, _, t, _, _ = harness
    assert c.post("/api/logout", headers=headers(t, "yan")).status_code == 200
    assert c.get("/api/me", headers=headers(t, "yan")).status_code == 401


def check_ticket_issues(call, token, db):
    """Through run.py over HTTP, including stored slots and actual write counts."""

    def counts():
        with db.connect() as con:
            return con.execute(
                "SELECT (SELECT count(*) FROM proposals) drafts, (SELECT count(*) FROM tickets) tickets"
            ).fetchone()

    def ask_http(question, previous=None):
        body = {"question": question}
        if previous:
            body.update(task_id=previous["task_id"], revision=previous["revision"])
        return json.loads(call("/api/ask", body, token))

    before = counts()
    for question in ["H20没有破损，帮我开工单", "H20并无破损，但是开个工单记录一下"]:
        result = ask_http(question)
        assert result["state"] == "clarify" and "事由" in result["answer"]
        assert "proposal_id" not in result and not result.get("eligible")

    start = ask_http("商品破损，请开工单")
    assert start["state"] == "clarify" and "订单号" in start["answer"]
    corrected = ask_http("H20，其实没有破损", start)
    repeated = ask_http("H20", corrected)
    for result in (corrected, repeated):
        assert result["state"] == "clarify" and "proposal_id" not in result
    assert counts() == before

    damage = ask_http("确认商品破损", repeated)
    delay = ask_http("D41物流没有更新，帮我开工单")
    for result, issue in [(damage, "商品破损"), (delay, "物流异常")]:
        assert result["state"] == "pending" and result["proposal_id"]
        assert result["eligible"] and issue in result["answer"]
    assert counts() == {"drafts": before["drafts"] + 2, "tickets": before["tickets"]}
    print(
        "HTTP issue validation: denials + correction 0 drafts, affirmations 2 drafts, 0 new tickets"
    )


def test_actual_run_entrypoint(harness):
    import subprocess
    import sys
    import time
    from urllib.request import Request, urlopen

    from psycopg.conninfo import conninfo_to_dict

    c, s, _, _, _, _ = harness
    db = conninfo_to_dict(s.database)
    import socket

    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    env = dict(
        os.environ,
        APP_PORT=str(port),
        DASHSCOPE_API_KEY="synthetic-test-key",
        DASHSCOPE_BASE_URL=s.base_url,
        QWEN_CHAT_MODEL=s.model,
        QWEN_EMBEDDING_MODEL=s.embedding_model,
        DEMO_PASSWORD=s.demo_password,
        MEI_PASSWORD="",
        YAN_PASSWORD="",
        POSTGRES_PASSWORD=db.get("password") or "synthetic-test-password",
        POSTGRES_DB=db["dbname"],
        POSTGRES_USER=db["user"],
        DB_HOST=db["host"],
        DB_PORT=db["port"],
        LANGFUSE_BASE_URL="",
        LANGFUSE_PUBLIC_KEY="",
        LANGFUSE_SECRET_KEY="",
    )
    root = Path(__file__).resolve().parents[1]
    proc = subprocess.Popen(
        [sys.executable, "run.py"],
        cwd=root,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    def call(path, data=None, token=None):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["Authorization"] = "Bearer " + token
        with urlopen(
            Request(
                url + path,
                headers=headers,
                data=json.dumps(data).encode() if data is not None else None,
            ),
            timeout=5,
        ) as r:
            return r.read()

    try:
        for _ in range(60):
            if proc.poll() is not None:
                raise RuntimeError("run.py exited before start")
            try:
                assert json.loads(call("/health"))["database"] == "postgresql"
                break
            except OSError:
                time.sleep(0.2)
        else:
            raise RuntimeError("run.py not healthy")
        assert "坐席工作台" in call("/").decode()
        tok = json.loads(
            call("/api/login", {"user_id": "lin", "password": s.demo_password})
        )["access_token"]
        assert (
            "已发货"
            in json.loads(call("/api/ask", {"question": "查询 D41"}, tok))["answer"]
        )
        db = harness[2]
        index(s, db, c.app.state.trace)
        check_ticket_issues(call, tok, db)
        if os.getenv("TEST_BROWSER"):
            browser_smoke(url, s.demo_password)
        print("Actual run.py + HTTP UI/login/agent smoke passed")
    finally:
        proc.terminate()
        proc.wait(timeout=15)


def test_quota_and_expiry_replay(harness):
    c, s, db, t, _, _ = harness
    index(s, db, c.app.state.trace)
    assert db.within_limit("test", 1)
    assert not db.within_limit("test", 1)
    body = {"question": "D41 准备物流异常工单", "request_id": "a" * 32}
    a = c.post("/api/ask", headers=headers(t), json=body).json()
    with db.connect() as con:
        con.execute(
            "UPDATE proposals SET expires_at=now()-interval '1 minute' WHERE id=%s",
            (a["proposal_id"],),
        )
    assert c.post("/api/ask", headers=headers(t), json=body).status_code == 409
    status = c.get("/api/tasks/" + a["task_id"], headers=headers(t)).json()
    assert status["state"] == "expired" and "proposal_id" not in status["response"]


def test_same_seat_busy(harness):
    c, s, db, t, requests, _ = harness
    before = len(requests)
    with db.connect() as con:
        con.execute("SELECT pg_advisory_xact_lock(57004003,hashtext('lin'))")
        assert (
            c.post(
                "/api/ask", headers=headers(t), json={"question": "查询 D41"}
            ).status_code
            == 429
        )
    assert len(requests) == before


def test_catalog_change_and_withdrawal(harness, tmp_path):
    c, s, db, t, _, _ = harness
    files = replace(s, policies=tmp_path)
    doc = tmp_path / "return.md"
    doc.write_text("退货资料\n\n新规定", encoding="utf-8")
    try:
        assert index(files, db, c.app.state.trace) == (2, 2)
        assert not c.get("/health").json()["policy_indexed"]
        doc.write_text("退货资料", encoding="utf-8")
        assert index(files, db, c.app.state.trace) == (1, 0)
        assert set(db.policy_inventory()) == {"return.md#1"}
        doc.write_text("", encoding="utf-8")
        with pytest.raises(ValueError):
            index(files, db, c.app.state.trace)
        assert len(db.policy_inventory()) == 1
    finally:
        index(s, db, c.app.state.trace)
