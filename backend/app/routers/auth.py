from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import AppError
from app.models import User
from app.services import auth as auth_service

SESSION_COOKIE = "hearthindex_session"

router = APIRouter(prefix="/auth", tags=["auth"])
DbSession = Annotated[Session, Depends(get_db)]


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class AuthStatus(BaseModel):
    setup_required: bool
    authenticated: bool
    username: str | None = None


# 所有需登入的路由共用的 dependency：沒有有效 session 一律 401。
def require_user(request: Request, db: DbSession) -> User:
    token = request.cookies.get(SESSION_COOKIE)
    settings = request.app.state.settings
    user = None
    if token:
        user = auth_service.resolve_session(
            db, token, timedelta(days=settings.session_max_idle_days)
        )
    if user is None:
        raise AppError(401, "unauthenticated", "請先登入")
    return user


# 寫入 session cookie；HttpOnly 防 XSS 讀取、SameSite=Strict 擋跨站請求。內網 HTTP 部署因此不設 Secure。
def _set_cookie(response: Response, request: Request, token: str) -> None:
    max_age = request.app.state.settings.session_max_idle_days * 86400
    response.set_cookie(
        SESSION_COOKIE, token, max_age=max_age, httponly=True, samesite="strict", path="/"
    )


# 不需登入：回報是否需要首次設定與目前是否已登入，前端路由守衛依此導向。
@router.get("/status", response_model=AuthStatus)
def status(request: Request, db: DbSession) -> AuthStatus:
    token = request.cookies.get(SESSION_COOKIE)
    user = None
    if token:
        settings = request.app.state.settings
        user = auth_service.resolve_session(
            db, token, timedelta(days=settings.session_max_idle_days)
        )
    return AuthStatus(
        setup_required=auth_service.setup_required(db),
        authenticated=user is not None,
        username=user.username if user else None,
    )


# 首次設定：建立管理員後直接登入，省去再輸入一次帳密。
@router.post("/setup", response_model=AuthStatus, status_code=201)
def setup(body: Credentials, request: Request, response: Response, db: DbSession) -> AuthStatus:
    user = auth_service.create_admin(db, body.username, body.password)
    token = auth_service.create_session(db, user)
    db.commit()
    _set_cookie(response, request, token)
    return AuthStatus(setup_required=False, authenticated=True, username=user.username)


# 登入成功發 cookie；失敗訊息不區分帳號或密碼錯誤。
@router.post("/login", response_model=AuthStatus)
def login(body: Credentials, request: Request, response: Response, db: DbSession) -> AuthStatus:
    user = auth_service.authenticate(db, body.username, body.password)
    token = auth_service.create_session(db, user)
    db.commit()
    _set_cookie(response, request, token)
    return AuthStatus(setup_required=False, authenticated=True, username=user.username)


# 登出：撤銷 session 並清除 cookie；未登入時也回 204，讓前端不必處理例外。
@router.post("/logout", status_code=204)
def logout(request: Request, response: Response, db: DbSession) -> None:
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        auth_service.revoke_session(db, token)
        db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")
