"""Application factory (all live adapters). Startup initializes PostgreSQL only."""
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.responses import FileResponse
from app.config import Settings,ROOT
from app.repositories.store import Store
from app.observability import Trace
from app.rag.retrieval import Retriever
from app.services.aftersales import AftersalesService
from app.agents.planner import live_planner,policy_writer
from app.agents.workflow import build_graph
from app.api.routes import router_for

def create_app(settings=None):
    settings=settings or Settings.from_env()
    store=Store(settings.database)
    trace=Trace(settings)
    service=AftersalesService(store,Retriever(store,settings,trace),policy_writer(settings,trace))
    graph=build_graph(service,live_planner(settings,trace),trace)
    @asynccontextmanager
    async def lifespan(app):
        store.init(settings.demo_password)
        try:
            yield
        finally:
            trace.flush()
    app=FastAPI(title="售后坐席 Agent",lifespan=lifespan)
    app.state.trace=trace
    app.include_router(router_for(store,service,graph,settings,trace))
    @app.get("/")
    def home():
        return FileResponse(ROOT/"app/static/index.html")
    @app.get("/health")
    def health():
        return {"status":"ok","database":"postgresql","model":settings.model,
                "policy_indexed":store.policies_ready(settings.embedding_model),
                "langfuse_configured":bool(settings.langfuse_host)}
    return app
