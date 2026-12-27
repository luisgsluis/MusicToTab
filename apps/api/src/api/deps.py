import secrets
import uuid
from typing import Annotated

import jwt as pyjwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from mtt_core.models import User
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.config import Settings, get_settings
from api.db import get_session
from api.security import decode_access_token, hash_password

bearer_scheme = HTTPBearer(auto_error=False)

SessionDep = Annotated[AsyncSession, Depends(get_session)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or missing credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def get_current_user_from_token(
    token: str | None, session: AsyncSession, settings: Settings
) -> User:
    if not token:
        raise _unauthorized()
    try:
        payload = decode_access_token(token, settings.jwt_secret)
        user_id = uuid.UUID(payload["sub"])
    except (pyjwt.PyJWTError, KeyError, ValueError) as exc:
        raise _unauthorized() from exc
    user = await session.get(User, user_id)
    if user is None:
        raise _unauthorized()
    return user


async def get_current_user(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)] = None,
) -> User:
    if settings.auth_disabled:
        user = await session.scalar(
            select(User).where(User.email == settings.auth_disabled_user_email.lower())
        )
        if user is None:
            user = User(
                email=settings.auth_disabled_user_email.lower(),
                password_hash=hash_password(secrets.token_urlsafe(32)),
            )
            session.add(user)
            await session.commit()
            await session.refresh(user)
        return user

    bearer_token = credentials.credentials if credentials else None
    cookie_token = request.cookies.get(settings.auth_cookie_name)
    using_cookie = bearer_token is None and cookie_token is not None
    if using_cookie and request.method not in {"GET", "HEAD", "OPTIONS"}:
        cookie_csrf = request.cookies.get(settings.csrf_cookie_name)
        header_csrf = request.headers.get("x-csrf-token")
        if not (
            cookie_csrf
            and header_csrf
            and secrets.compare_digest(cookie_csrf, header_csrf)
        ):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Invalid or missing CSRF token")
    raw = bearer_token or cookie_token
    return await get_current_user_from_token(raw, session, settings)


CurrentUser = Annotated[User, Depends(get_current_user)]


async def get_admin_user(user: CurrentUser, settings: SettingsDep) -> User:
    if (
        (user.google_sub is None and not settings.auth_disabled)
        or user.email.strip().lower() != settings.admin_google_email.strip().lower()
    ):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Administrator access required")
    return user


AdminUser = Annotated[User, Depends(get_admin_user)]
