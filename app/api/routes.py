from uuid import uuid4
from fastapi import APIRouter, Header, HTTPException, Depends
from fastapi.security import HTTPBearer,HTTPAuthorizationCredentials
from pydantic import BaseModel,ConfigDict,Field,StrictBool
import logging
from app.auth.identity import authenticate

class Ask(BaseModel):
    model_config=ConfigDict(extra="forbid")
    question:str=Field(min_length=1,max_length=500)
class Confirmation(BaseModel):
    model_config=ConfigDict(extra="forbid")
    proposal_id:str=Field(min_length=32,max_length=32)
    confirm:StrictBool
class Login(BaseModel):
    model_config=ConfigDict(extra="forbid")
    user_id:str=Field(min_length=1,max_length=30)
    password:str=Field(min_length=1,max_length=200)

def router_for(store,service,graph,settings,trace):
    router=APIRouter(prefix="/api")
    bearer=HTTPBearer(auto_error=False)
    def token(credentials:HTTPAuthorizationCredentials|None=Depends(bearer)):
        if not credentials:
            raise HTTPException(401,"请登录")
        return credentials.credentials
    def actor(t=Depends(token)):
        return authenticate(store,t)
    @router.post("/login")
    def login(body:Login):
        t=store.login(body.user_id,body.password)
        if not t:
            raise HTTPException(401,"用户名或密码错误")
        return {"access_token":t,"token_type":"bearer"}
    @router.post("/logout")
    def logout(t=Depends(token)):
        store.logout(t)
        return {"status":"ok"}
    @router.get("/me")
    def me(a=Depends(actor)):
        return {"user_id":a.user_id,"store_id":a.store_id,"model":settings.model}
    @router.get("/orders/{code}")
    def order(code:str,a=Depends(actor)):
        return service.order_status(a,code.upper())
    @router.post("/ask")
    def ask(body:Ask,a=Depends(actor)):
        local=uuid4().hex
        try:
            with trace.span("aftersales-agent","agent",metadata={"request_id":local}) as obs:
                trace_id=trace.trace_id()
                result=graph.invoke({"actor":a,"question":body.question,"trace":local})
                if obs: obs.update(output={"intent":result["plan"].intent})
                return {**result["result"],"trace_id":local,"langfuse_trace_id":trace_id,
                        "model":settings.model,"intent":result["plan"].intent}
        except Exception as exc:
            # No raw errors, HTTP headers, prompts or secrets in server logs.
            logging.warning("Agent failure request=%s type=%s",local,type(exc).__name__)
            raise HTTPException(503,detail={"message":"模型、检索或数据库暂不可用。检查服务日志与配置；未调用离线替代。",
                                           "trace_id":local})
    @router.post("/confirm")
    def confirm(body:Confirmation,a=Depends(actor)):
        if body.confirm is not True:
            raise HTTPException(400,"尚未明确确认")
        local=uuid4().hex
        with trace.span("ticket-confirm","tool",metadata={"request_id":local}) as obs:
            result=store.confirm(a,body.proposal_id,local)
            if not result:
                raise HTTPException(404,"不可确认该草稿")
            if obs: obs.update(output={"duplicate":result["duplicate"]})
            return {**result,"trace_id":local,"langfuse_trace_id":trace.trace_id()}
    @router.get("/tickets")
    def tickets(a=Depends(actor)):
        return store.tickets(a)
    return router
