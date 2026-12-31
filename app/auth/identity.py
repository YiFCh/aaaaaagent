from dataclasses import dataclass

from fastapi import HTTPException


@dataclass(frozen=True)
class Actor:
    user_id: str
    store_id: str


def authenticate(store, token):
    seat = store.seat(token) if token else None
    if not seat:
        raise HTTPException(401, "登录失效，请重新登录")
    return Actor(**seat)
