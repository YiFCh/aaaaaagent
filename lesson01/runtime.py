"""第一章专用入口。复用成品的登录会话和查询服务，不加载模型配置。"""

from pathlib import Path

from fastapi import APIRouter, Depends, FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from app.auth.identity import authenticate
from app.repositories.store import Store
from app.services.aftersales import AftersalesService

store = Store(
    "postgresql://student:lesson01_local@127.0.0.1:55431/desk_lesson01?connect_timeout=3"
)
router = APIRouter(prefix="/api")
bearer = HTTPBearer(auto_error=False)
# 这里只使用 order_status，它唯一的依赖是 Store。
reference = AftersalesService(store, retriever=None, writer=None)


class Login(BaseModel):
    user_id: str
    password: str


def actor(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    return authenticate(store, credentials.credentials if credentials else None)


@router.post("/login")
def login(body: Login):
    token = store.login(body.user_id, body.password)
    if not token:
        raise HTTPException(401, "登录失败")
    return {"access_token": token}


@router.post("/logout")
def logout(credentials: HTTPAuthorizationCredentials = Depends(bearer)):
    if credentials:
        store.logout(credentials.credentials)
    return {"ok": True}


@router.get("/reference/{code}")
def preview(code: str, a=Depends(actor)):
    return reference.order_status(a, code.upper())


def create_app():
    app = FastAPI(title="第一章 · 订单查询")
    app.include_router(router)

    @app.get("/")
    def desk():
        return FileResponse(Path(__file__).with_name("desk.html"))

    return app
