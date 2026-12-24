from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Request
from sqlalchemy import delete, func, select

from .models import LoginAttempt, User, UserSession, utcnow

PASSWORDS = PasswordHasher()
DUMMY_HASH = PASSWORDS.hash(secrets.token_urlsafe(32))
COOKIE_NAME = "workbench_session"


class AuthError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def user_dict(user: User) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "role": user.role,
        "enabled": user.enabled,
    }


def check_origin(request: Request):
    origin = request.headers.get("origin")
    if origin and urlsplit(origin).netloc != request.headers.get("host"):
        raise AuthError(403, "origin_rejected", "请求来源不受信任")


def login(request: Request, username: str, password: str):
    check_origin(request)
    now = utcnow()
    ip = request.client.host if request.client else "unknown"
    keys = [(digest(f"ip:{ip}"), 30), (digest(f"user:{username}"), 5)]
    with request.app.state.session_factory() as db:
        db.execute(
            delete(LoginAttempt).where(
                LoginAttempt.created_at < now - timedelta(minutes=15)
            )
        )
        for key, limit in keys:
            if (
                db.scalar(
                    select(func.count())
                    .select_from(LoginAttempt)
                    .where(LoginAttempt.client_key == key)
                )
                >= limit
            ):
                raise AuthError(
                    429, "login_rate_limited", "登录尝试过多，请 15 分钟后重试"
                )
        for key, _ in keys:
            db.add(LoginAttempt(client_key=key, created_at=now))
        db.commit()
        user = db.scalar(select(User).where(User.username == username))
        try:
            valid = PASSWORDS.verify(
                user.password_hash if user else DUMMY_HASH, password
            )
        except VerificationError:
            valid = False
        if not valid or user is None or not user.enabled:
            raise AuthError(401, "invalid_credentials", "账号或密码错误")
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        db.execute(delete(UserSession).where(UserSession.expires_at < now))
        db.add(
            UserSession(
                token_hash=digest(token),
                user_id=user.id,
                csrf_token=csrf,
                expires_at=now
                + timedelta(hours=request.app.state.settings.session_hours),
            )
        )
        db.execute(
            delete(LoginAttempt).where(
                LoginAttempt.client_key == digest(f"user:{username}")
            )
        )
        db.commit()
        return {"user": user_dict(user), "csrf_token": csrf}, token


def current_session(request: Request):
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        raise AuthError(401, "authentication_required", "请先登录")
    with request.app.state.session_factory() as db:
        session = db.get(UserSession, digest(token))
        if (
            session is None
            or session.expires_at <= utcnow()
            or not session.user.enabled
        ):
            raise AuthError(401, "session_expired", "登录已失效，请重新登录")
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            check_origin(request)
            if not secrets.compare_digest(
                request.headers.get("x-csrf-token", ""), session.csrf_token
            ):
                raise AuthError(403, "csrf_rejected", "请求校验失败，请刷新后重试")
        return {"user": user_dict(session.user), "csrf_token": session.csrf_token}


def require_role(request: Request, *roles: str) -> dict:
    session = current_session(request)
    if session["user"]["role"] not in roles:
        raise AuthError(403, "permission_denied", "当前账号没有操作权限")
    return session["user"]
