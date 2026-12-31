"""Application factory (all live adapters). Startup initializes PostgreSQL only."""

from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.agents.planner import live_planner, policy_writer
from app.agents.workflow import build_graph
from app.api.routes import router_for
from app.config import ROOT, Settings
from app.observability import Trace
from app.rag.retrieval import Retriever
from app.repositories.store import Store
from app.repositories.tasks import Busy, Conflict, NotFound
from app.services.aftersales import AftersalesService


def create_app(settings=None):
    settings = settings or Settings.from_env()
    store = Store(settings.database)
    trace = Trace(settings)
    service = AftersalesService(
        store, Retriever(store, settings, trace), policy_writer(settings, trace)
    )
    graph = build_graph(service, live_planner(settings, trace), trace)

    @asynccontextmanager
    async def lifespan(app):
        store.init(settings.demo_password, settings.seat_passwords)
        try:
            yield
        finally:
            trace.flush()

    app = FastAPI(title="售后坐席 Agent", lifespan=lifespan)
    app.state.trace = trace
    app.mount("/static", StaticFiles(directory=ROOT / "app/static"), name="static")

    # Avoid echoing invalid input (notably login passwords) in validation errors.
    def handler(status, message):
        async def respond(request, exc):
            return JSONResponse({"detail": message}, status_code=status)

        return respond

    for kind, status, message in [
        (RequestValidationError, 422, "输入格式不正确"),
        (Busy, 429, "请求频繁或上次任务仍在处理，请稍后重试"),
        (Conflict, 409, "任务或证据已改变，请刷新任务后核实"),
        (NotFound, 404, "无法访问该任务"),
        (psycopg.Error, 503, "数据库暂不可用，请先刷新任务核对结果"),
    ]:
        app.add_exception_handler(kind, handler(status, message))
    app.include_router(router_for(store, service, graph, settings, trace))

    @app.get("/")
    def home():
        return FileResponse(ROOT / "app/static/index.html")

    @app.get("/health")
    def health():
        return {
            "status": "ok",
            "database": "postgresql",
            "model": settings.model,
            "policy_indexed": service.retriever.ready(),
            "langfuse_configured": bool(settings.langfuse_host),
        }

    return app
