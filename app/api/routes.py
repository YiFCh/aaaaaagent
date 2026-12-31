import logging
from time import perf_counter
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, StrictBool, model_validator

from app.auth.identity import authenticate
from app.observability import measure
from app.repositories.tasks import Busy, Conflict, NotFound, Turn, cancel, visible_tasks


class Ask(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=500, pattern=r"\S")
    request_id: str | None = Field(default=None, pattern="^[a-f0-9]{32}$")
    task_id: str | None = Field(default=None, pattern="^[a-f0-9]{32}$")
    revision: int | None = Field(default=None, ge=1, strict=True)

    @model_validator(mode="after")
    def require_revision(self):
        if (self.task_id is None) != (self.revision is None):
            raise ValueError("恢复需要 task_id 和 revision")
        return self


class Confirmation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    proposal_id: str = Field(min_length=32, max_length=32)
    confirm: StrictBool


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user_id: str = Field(min_length=1, max_length=30)
    password: str = Field(min_length=1, max_length=200)


def router_for(store, service, graph, settings, trace):
    router = APIRouter(prefix="/api")
    bearer = HTTPBearer(auto_error=False)

    def token(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        if not credentials:
            raise HTTPException(401, "请登录")
        return credentials.credentials

    def actor(t=Depends(token)):
        return authenticate(store, t)

    @router.post("/login")
    def login(body: Login):
        if not store.within_limit(
            "login:"
            + (body.user_id if body.user_id in ("lin", "yan", "mei") else "unknown"),
            10,
        ):
            raise Busy()
        t = store.login(body.user_id, body.password)
        if not t:
            raise HTTPException(401, "用户名或密码错误")
        return {"access_token": t, "token_type": "bearer"}

    @router.post("/logout")
    def logout(t=Depends(token)):
        store.logout(t)
        return {"status": "ok"}

    @router.get("/me")
    def me(a=Depends(actor)):
        return {"user_id": a.user_id, "store_id": a.store_id, "model": settings.model}

    @router.get("/orders/{code}")
    def order(code: str, a=Depends(actor)):
        return service.order_status(a, code.upper())

    @router.get("/tasks")
    def tasks(a=Depends(actor)):
        return visible_tasks(store, a)

    @router.get("/tasks/{task_id}")
    def resume(task_id: str, a=Depends(actor)):
        return visible_tasks(store, a, task_id)

    @router.post("/tasks/{task_id}/cancel")
    def cancel_task(task_id: str, a=Depends(actor)):
        return cancel(store, a, task_id, uuid4().hex)

    @router.post("/ask")
    def ask(body: Ask, a=Depends(actor)):
        local = uuid4().hex
        started = perf_counter()
        if not store.within_limit("ask:" + a.user_id, 60):
            raise Busy()
        try:
            with store.connect() as con, measure() as usage:
                turn = Turn(con, store, a, body)
                cached = turn.begin()
                if cached:
                    return cached
                with trace.span(
                    "aftersales-agent", "agent", metadata={"request_id": local}
                ) as obs:
                    state = graph.invoke(
                        {
                            "actor": a,
                            "question": body.question,
                            "trace": local,
                            "previous": turn.previous,
                        }
                    )
                    result = state["result"]
                    plan = state["plan"]
                    intent = (
                        "clarify" if result.get("state") == "clarify" else plan.intent
                    )
                    usage["elapsed_ms"] = round((perf_counter() - started) * 1000)
                    if obs:
                        obs.update(output={"intent": intent, **usage})
                    return turn.save(
                        plan,
                        {
                            **result,
                            "trace_id": local,
                            "langfuse_trace_id": trace.trace_id(),
                            "model": settings.model,
                            "intent": intent,
                            "usage": usage,
                        },
                    )
        except (Conflict, NotFound, Busy):
            raise
        except Exception as exc:
            logging.warning(
                "Agent failure request=%s type=%s", local, type(exc).__name__
            )
            raise HTTPException(
                503,
                detail={
                    "message": "模型、检索或数据库暂不可用。请检查索引或重试；未调用离线替代。",
                    "trace_id": local,
                    "usage": usage if "usage" in locals() else {},
                },
            ) from None

    @router.post("/confirm")
    def confirm(body: Confirmation, a=Depends(actor)):
        if body.confirm is not True:
            raise HTTPException(400, "尚未明确确认")
        local = uuid4().hex
        with trace.span(
            "ticket-confirm", "tool", metadata={"request_id": local}
        ) as obs:
            result = store.confirm(a, body.proposal_id, local)
            if not result:
                raise HTTPException(404, "不可确认该草稿")
            if obs:
                obs.update(output={"duplicate": result["duplicate"]})
            return {**result, "trace_id": local, "langfuse_trace_id": trace.trace_id()}

    @router.get("/tickets")
    def tickets(a=Depends(actor)):
        return store.tickets(a)

    return router
