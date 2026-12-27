import secrets
from datetime import UTC, datetime

from fastapi import APIRouter, HTTPException, Request, Response, status
from google.auth.exceptions import GoogleAuthError
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import select

from api.demo_projects import provision_demo_projects
from api.deps import CurrentUser, SessionDep, SettingsDep
from api.models import LoginEvent, User
from api.security import (
    create_access_token,
    hash_password,
    verify_google_credential,
    verify_password,
)

router = APIRouter(prefix="/v1/auth", tags=["auth"])


class GoogleLoginRequest(BaseModel):
    credential: str = Field(min_length=100, max_length=8192)


class GoogleConfigResponse(BaseModel):
    enabled: bool
    client_id: str | None = None


class LocalRegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=72)


class LocalLoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserResponse(BaseModel):
    id: str
    email: str
    display_name: str | None = None
    avatar_url: str | None = None
    created_at: datetime | None = None
    is_admin: bool = False


class SessionResponse(BaseModel):
    authenticated: bool = True
    user: UserResponse


class CsrfResponse(BaseModel):
    token: str


def user_response(user: User, settings) -> UserResponse:
    return UserResponse(
        id=str(user.id),
        email=user.email,
        display_name=user.display_name,
        avatar_url=user.avatar_url,
        created_at=user.created_at,
        is_admin=(
            (user.google_sub is not None or settings.auth_disabled)
            and user.email.strip().lower() == settings.admin_google_email.strip().lower()
        ),
    )


def set_session_cookies(response: Response, user: User, settings) -> None:
    token = create_access_token(str(user.id), settings.jwt_secret, settings.jwt_expire_minutes)
    max_age = settings.jwt_expire_minutes * 60
    response.set_cookie(
        settings.auth_cookie_name,
        token,
        max_age=max_age,
        httponly=True,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
    )
    response.set_cookie(
        settings.csrf_cookie_name,
        secrets.token_urlsafe(32),
        max_age=max_age,
        httponly=False,
        secure=settings.cookie_secure,
        samesite=settings.cookie_samesite,
        path="/",
    )


def require_local_password_auth(settings) -> None:
    if settings.environment.lower() not in {"local", "test", "dev", "development"}:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


@router.post("/register", status_code=status.HTTP_201_CREATED, response_model=UserResponse)
async def local_register(
    body: LocalRegisterRequest, session: SessionDep, settings: SettingsDep
) -> UserResponse:
    """Compatibilidad exclusiva de tests/local; nunca está disponible en producción."""
    require_local_password_auth(settings)
    existing = await session.scalar(select(User).where(User.email == body.email.lower()))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="This email is already registered"
        )
    user = User(email=body.email.lower(), password_hash=hash_password(body.password))
    session.add(user)
    await session.commit()
    await session.refresh(user)
    return user_response(user, settings)


@router.post("/login", response_model=SessionResponse)
async def local_login(
    body: LocalLoginRequest,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
) -> SessionResponse:
    require_local_password_auth(settings)
    user = await session.scalar(select(User).where(User.email == body.email.lower()))
    if user is None or not verify_password(body.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password"
        )
    session.add(LoginEvent(user_id=user.id, provider="password"))
    await session.commit()
    set_session_cookies(response, user, settings)
    return SessionResponse(user=user_response(user, settings))


@router.get("/google/config", response_model=GoogleConfigResponse)
async def google_config(settings: SettingsDep) -> GoogleConfigResponse:
    enabled = not settings.auth_disabled and bool(settings.google_client_id)
    return GoogleConfigResponse(
        enabled=enabled,
        client_id=settings.google_client_id if enabled else None,
    )


@router.post("/google", response_model=SessionResponse)
async def google_login(
    body: GoogleLoginRequest,
    response: Response,
    session: SessionDep,
    settings: SettingsDep,
) -> SessionResponse:
    if settings.auth_disabled or not settings.google_client_id:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google sign-in is not configured",
        )
    try:
        claims = await verify_google_credential(body.credential, settings.google_client_id)
    except (GoogleAuthError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google could not verify this account",
        ) from exc

    email = str(claims.get("email") or "").strip().lower()
    google_sub = str(claims.get("sub") or "").strip()
    if not email or not google_sub or claims.get("email_verified") is not True:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Google did not provide a verified email address",
        )

    user = await session.scalar(select(User).where(User.google_sub == google_sub))
    if user is None:
        user = await session.scalar(select(User).where(User.email == email))
        if user is not None and user.google_sub not in (None, google_sub):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This email is linked to a different Google account",
            )
    if user is None:
        # No se almacena una contraseña para cuentas Google; el marcador no es un hash válido.
        user = User(email=email, password_hash="!google", google_sub=google_sub)
        session.add(user)
        await session.flush()
    else:
        user.google_sub = google_sub

    user.email = email
    user.display_name = str(claims.get("name") or "").strip() or None
    user.avatar_url = str(claims.get("picture") or "").strip() or None
    user.last_login_at = datetime.now(UTC)
    await provision_demo_projects(session, user)
    session.add(LoginEvent(user_id=user.id, provider="google"))
    await session.commit()
    await session.refresh(user)

    set_session_cookies(response, user, settings)
    return SessionResponse(user=user_response(user, settings))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(response: Response, settings: SettingsDep, _: CurrentUser) -> None:
    response.delete_cookie(settings.auth_cookie_name, path="/")
    response.delete_cookie(settings.csrf_cookie_name, path="/")


@router.get("/csrf", response_model=CsrfResponse)
async def csrf_token(
    request: Request, response: Response, settings: SettingsDep, _: CurrentUser
) -> CsrfResponse:
    """Entrega el double-submit token a la web alojada en un origen distinto al de la API."""
    token = request.cookies.get(settings.csrf_cookie_name) or secrets.token_urlsafe(32)
    if not request.cookies.get(settings.csrf_cookie_name):
        response.set_cookie(
            settings.csrf_cookie_name,
            token,
            max_age=settings.jwt_expire_minutes * 60,
            httponly=False,
            secure=settings.cookie_secure,
            samesite=settings.cookie_samesite,
            path="/",
        )
    return CsrfResponse(token=token)


@router.get("/me", response_model=UserResponse)
async def me(user: CurrentUser, settings: SettingsDep) -> UserResponse:
    return user_response(user, settings)
