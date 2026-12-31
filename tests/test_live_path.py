"""Integration suite: real PostgreSQL/pgvector and real SDK clients to local HTTP test servers.
No internet model or real Langfuse account is contacted. TEST_DATABASE_URL must be disposable.
"""
import os,json,gzip
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from threading import Thread
from dataclasses import replace
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from app.config import Settings
from app.main import create_app
from app.repositories.store import Store
from app.rag.index import index
from app.observability import Trace

@pytest.fixture(scope="module")
def harness():
    dsn=os.getenv("TEST_DATABASE_URL")
    if not dsn or os.getenv("TEST_ALLOW_DISPOSABLE")!="1":
        pytest.skip("Need explicitly disposable PostgreSQL: TEST_DATABASE_URL + TEST_ALLOW_DISPOSABLE=1")
    requests=[]; spans=[]
    class Provider(BaseHTTPRequestHandler):
        def do_POST(self):
            raw=self.rfile.read(int(self.headers["Content-Length"]))
            if self.headers.get("Content-Encoding")=="gzip": raw=gzip.decompress(raw)
            if "/otel/" in self.path:
                from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
                msg=ExportTraceServiceRequest.FromString(raw)
                for resource in msg.resource_spans:
                    for scope in resource.scope_spans:
                        spans.extend(scope.spans)
                self.send_response(200);self.send_header("Content-Type","application/x-protobuf");self.end_headers()
                return
            data=json.loads(raw); requests.append((self.path,data))
            if self.path.endswith("/embeddings"):
                def vec(text):
                    v=[0.]*1024
                    v[0 if "退货" in text else 1]=1.
                    return v
                response={"object":"list","model":"test-embedding","data":[{"object":"embedding","index":i,"embedding":vec(t)}
                        for i,t in enumerate(data["input"])],"usage":{"prompt_tokens":10,"total_tokens":10}}
            elif self.path.endswith("/chat/completions"):
                tool=data["tools"][0]["function"]["name"]; q=data["messages"][-1]["content"]
                if "强制失败" in q:
                    self.send_response(500);self.end_headers();return
                if tool=="PolicyAnswer":
                    arg={"answer":q.split("[returns-v1.md#1] ")[1].split("\n")[0],"cited_sources":["returns-v1.md#1"]}
                elif "退货" in q:
                    arg={"intent":"policy","order_code":None,"issue":None}
                elif "工单" in q:
                    arg={"intent":"ticket","order_code":"D41","issue":"物流异常"}
                elif "物流" in q:
                    arg={"intent":"logistics","order_code":"D41","issue":None}
                else:
                    arg={"intent":"status","order_code":"A7" if "A7" in q else "D41","issue":None}
                response={"id":"test-completion","object":"chat.completion","created":1,"model":"test-model",
                    "choices":[{"index":0,"finish_reason":"tool_calls","message":{"role":"assistant","content":None,
                    "tool_calls":[{"id":"call-test","type":"function","function":{"name":tool,"arguments":json.dumps(arg)}}]}}],
                    "usage":{"prompt_tokens":10,"completion_tokens":10,"total_tokens":20}}
            else:
                self.send_response(404);self.end_headers();return
            raw=json.dumps(response).encode()
            self.send_response(200);self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(raw)));self.end_headers();self.wfile.write(raw)
        def log_message(self,*args): pass
    server=ThreadingHTTPServer(("127.0.0.1",0),Provider)
    thread=Thread(target=server.serve_forever,daemon=True);thread.start()
    root=f"http://127.0.0.1:{server.server_port}"
    settings=Settings(database=dsn,api_key="synthetic-test-key",demo_password="synthetic-test-password",
                      model="test-model",embedding_model="test-embedding",base_url=root+"/v1",
                      langfuse_host=root,langfuse_public_key="pk-lf-test-only",langfuse_secret_key="sk-lf-test-only")
    try:
        store=Store(dsn)
        with TestClient(create_app(settings)) as client:
            tokens={u:client.post("/api/login",json={"user_id":u,"password":settings.demo_password}).json()["access_token"]
                    for u in ("lin","mei","yan")}
            yield client,settings,store,tokens,requests,spans
    finally:
        server.shutdown();server.server_close();thread.join()

def headers(tokens,user="lin"):
    return {"Authorization":"Bearer "+tokens[user]}

def ask(h,q,user="lin"):
    c,_,_,tokens,_,_=h
    r=c.post("/api/ask",headers=headers(tokens,user),json={"question":q})
    assert r.status_code==200,r.text
    return r.json()
def draft(h):
    return ask(h,"为 D41 创建物流异常工单")["proposal_id"]
def confirm(h,p,user="lin",yes=True):
    c,_,_,tokens,_,_=h
    return c.post("/api/confirm",headers=headers(tokens,user),json={"proposal_id":p,"confirm":yes})

def test_health_login(harness):
    c,s,db,t,_,_=harness
    assert c.get("/").status_code==200 and c.get("/health").json()["database"]=="postgresql"
    assert c.post("/api/login",json={"user_id":"lin","password":"wrong"}).status_code==401
    assert c.get("/api/orders/D41").status_code==401
    assert c.get("/api/me",headers=headers(t)).json()["user_id"]=="lin"
    with db.connect() as con:
        assert con.execute("SELECT count(*) AS n FROM schema_migrations").fetchone()["n"]==3
        assert con.execute("SELECT extversion FROM pg_extension WHERE extname='vector'").fetchone()
        assert con.execute("SELECT password_hash FROM seats WHERE user_id='lin'").fetchone()["password_hash"]!=s.demo_password
        assert con.execute("SELECT count(*) AS n FROM sessions WHERE token_hash=%s",(t["lin"],)).fetchone()["n"]==0

def test_true_model_wire_and_scope(harness):
    c,s,db,t,requests,_=harness
    a=ask(harness,"查 D41")
    assert "已发货" in a["answer"] and a["model"]=="test-model" and a["langfuse_trace_id"]
    assert "不可查询" in ask(harness,"查 D41","mei")["answer"]
    assert "运输中" in ask(harness,"查 A7","yan")["answer"]
    assert "未发货" in ask(harness,"查 A7")["answer"]
    assert "DEMO-001" in ask(harness,"查 D41 物流")["answer"]
    assert ask(harness,"用户没提订单号")["intent"]=="clarify"
    assert c.post("/api/ask",headers=headers(t),json={"question":"查 D41","store_id":"S"}).status_code==422
    assert any(path.endswith("/chat/completions") for path,_ in requests)

def test_policy_embedding_pgvector(harness):
    c,s,store,_,requests,_=harness
    trace=c.app.state.trace
    assert index(s,store,trace)==(13,13)
    initial=sum(path.endswith("/embeddings") for path,_ in requests)
    assert index(s,store,trace)==(13,0)
    assert sum(path.endswith("/embeddings") for path,_ in requests)==initial
    a=ask(harness,"退货政策是什么")
    assert "7 天" in a["answer"] and a["sources"][0]["source"]=="returns-v1.md#1" and a["sources"][0]["score"]==1
    with store.connect() as con:
        assert con.execute("SELECT vector_dims(embedding) AS dim FROM policy_chunks LIMIT 1").fetchone()["dim"]==1024
    trace.flush()

def test_permission_idempotency_concurrency(harness):
    c,s,store,t,_,_=harness
    p=draft(harness)
    before=len(c.get("/api/tickets",headers=headers(t)).json())
    assert confirm(harness,p,"mei").status_code==404
    assert confirm(harness,p,"yan").status_code==404
    assert confirm(harness,p,yes=False).status_code==400
    assert confirm(harness,p,yes="true").status_code==422
    assert len(c.get("/api/tickets",headers=headers(t)).json())==before
    with ThreadPoolExecutor(max_workers=6) as pool:
        results=list(pool.map(lambda _:confirm(harness,p).json(),range(6)))
    assert len({r["ticket_id"] for r in results})==1
    assert sum(not r["duplicate"] for r in results)==1
    assert len(c.get("/api/tickets",headers=headers(t)).json())==before+1

def test_expiry_and_reassignment(harness):
    _,_,db,_,_,_=harness
    p=draft(harness)
    with db.connect() as con:
        con.execute("UPDATE proposals SET expires_at=now()-interval '1 minute' WHERE id=%s",(p,))
    assert confirm(harness,p).status_code==404
    p=draft(harness)
    with db.connect() as con:
        con.execute("UPDATE orders SET assignee='mei' WHERE store_id='N' AND code='D41'")
    try:
        assert confirm(harness,p).status_code==404
    finally:
        with db.connect() as con:
            con.execute("UPDATE orders SET assignee='lin' WHERE store_id='N' AND code='D41'")

def test_failure_no_fallback_and_trace(harness):
    c,s,db,t,request,spans=harness
    r=c.post("/api/ask",headers=headers(t),json={"question":"强制失败"})
    assert r.status_code==503 and "离线替代" in r.text
    c.app.state.trace.flush()
    names={x.name for x in spans}
    assert {"aftersales-agent","qwen-intent","status","query-embedding","pgvector-cosine-search","qwen-grounded-answer","ticket-confirm"}<=names,names
    # No passwords, token or original question in the OTel export.
    exported=str(spans)
    assert s.demo_password not in exported and t["lin"] not in exported and "查 D41 物流" not in exported
    print("Captured Langfuse OTLP span names:",sorted(names))

def test_logout(harness):
    c,s,_,t,_,_=harness
    assert c.post("/api/logout",headers=headers(t,"yan")).status_code==200
    assert c.get("/api/me",headers=headers(t,"yan")).status_code==401

def test_actual_run_entrypoint(harness):
    import subprocess,sys,time
    from urllib.request import urlopen,Request
    from psycopg.conninfo import conninfo_to_dict
    c,s,_,_,_,_=harness
    db=conninfo_to_dict(s.database)
    env=dict(os.environ,DASHSCOPE_API_KEY="synthetic-test-key",DASHSCOPE_BASE_URL=s.base_url,
        QWEN_CHAT_MODEL=s.model,QWEN_EMBEDDING_MODEL=s.embedding_model,
        DEMO_PASSWORD=s.demo_password,POSTGRES_PASSWORD=db.get("password") or "synthetic-test-password",
        POSTGRES_DB=db["dbname"],POSTGRES_USER=db["user"],DB_HOST=db["host"],DB_PORT=db["port"],
        LANGFUSE_BASE_URL="",LANGFUSE_PUBLIC_KEY="",LANGFUSE_SECRET_KEY="")
    root=Path(__file__).resolve().parents[1]
    proc=subprocess.Popen([sys.executable,"run.py"],cwd=root,env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    def call(path,data=None,token=None):
        headers={"Content-Type":"application/json"}
        if token: headers["Authorization"]="Bearer "+token
        with urlopen(Request("http://127.0.0.1:8000"+path,headers=headers,
                             data=json.dumps(data).encode() if data is not None else None),timeout=5) as r:
            return r.read()
    try:
        for _ in range(60):
            if proc.poll() is not None:
                raise RuntimeError("run.py exited before start")
            try:
                assert json.loads(call("/health"))["database"]=="postgresql"
                break
            except OSError: time.sleep(.2)
        else: raise RuntimeError("run.py not healthy")
        assert "坐席工作台" in call("/").decode()
        tok=json.loads(call("/api/login",{"user_id":"lin","password":s.demo_password}))["access_token"]
        assert "已发货" in json.loads(call("/api/ask",{"question":"查询 D41"},tok))["answer"]
        print("Actual run.py + HTTP UI/login/agent smoke passed")
    finally:
        proc.terminate();proc.wait(timeout=15)
