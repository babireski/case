"""JWT authentication: administrator login and the dependency that protects the data endpoints."""

from __future__ import annotations

import secrets
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict

from api.config import Settings, get_settings
from api.schemas import ErrorOut

ALGORITHM = "HS256"
INVALID_CREDENTIALS = "Credenciais inválidas"
INVALID_TOKEN = "Token ausente ou inválido"
EXPIRED_TOKEN = "Token expirado"
UNAUTHORIZED_HEADERS = {"WWW-Authenticate": "Bearer"}

# auto_error is off so that a missing header gets the same message and status as a bad token.
bearer_scheme = HTTPBearer(auto_error=False, description="Token obtido em /api/authentication/login")

router = APIRouter(prefix="/api/authentication", tags=["authentication"])


class LoginIn(BaseModel):
    """Administrator credentials."""

    model_config = ConfigDict(extra="forbid")

    username: str
    password: str


class TokenOut(BaseModel):
    """Access token issued on login."""

    access_token: str
    token_type: str = "bearer"
    expires_in: int


def utc_now() -> datetime:
    """Return the current time in UTC. Replaced in tests to control the clock."""
    return datetime.now(timezone.utc)


def get_clock() -> Callable[[], datetime]:
    """Return the function that gives the current time."""
    return utc_now


def unauthorized(detail: str) -> HTTPException:
    """Build a 401 response with the Bearer challenge."""
    return HTTPException(status_code=401, detail=detail, headers=UNAUTHORIZED_HEADERS)


def create_token(subject: str, settings: Settings, now: datetime) -> str:
    """Return an HS256 token for the subject, valid for `settings.token_minutes` from `now`."""
    expiration = now + timedelta(minutes=settings.token_minutes)
    claims = {"sub": subject, "iat": int(now.timestamp()), "exp": int(expiration.timestamp())}
    return jwt.encode(claims, settings.jwt_secret.get_secret_value(), algorithm=ALGORITHM)


def decode_token(token: str, settings: Settings, now: datetime) -> str:
    """Return the subject of a valid token, or raise a 401 error."""
    try:
        claims = jwt.decode(
            token,
            settings.jwt_secret.get_secret_value(),
            algorithms=[ALGORITHM],
            # Expiration is checked below against the injected clock.
            options={"require": ["exp", "sub"], "verify_exp": False},
        )
    except jwt.InvalidTokenError:
        raise unauthorized(INVALID_TOKEN) from None
    subject = claims["sub"]
    expiration = claims["exp"]
    if not isinstance(subject, str) or isinstance(expiration, bool) or not isinstance(expiration, int):
        raise unauthorized(INVALID_TOKEN)
    if now.timestamp() >= expiration:
        raise unauthorized(EXPIRED_TOKEN)
    return subject


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
    settings: Annotated[Settings, Depends(get_settings)],
    clock: Annotated[Callable[[], datetime], Depends(get_clock)],
) -> str:
    """Return the authenticated user name, or answer 401 when the token is missing or invalid."""
    if credentials is None:
        raise unauthorized(INVALID_TOKEN)
    return decode_token(credentials.credentials, settings, clock())


def credentials_match(username: str, password: str, settings: Settings) -> bool:
    """Compare both fields in constant time, without short-circuiting on the user name."""
    user_ok = secrets.compare_digest(username.encode(), settings.admin_user.encode())
    password_ok = secrets.compare_digest(
        password.encode(), settings.admin_password.get_secret_value().encode()
    )
    return user_ok and password_ok


@router.post(
    "/login",
    response_model=TokenOut,
    summary="Login do administrador",
    description=(
        "Recebe usuário e senha em JSON e retorna um token de acesso (JWT) com expiração. "
        "Envie o token no cabeçalho `Authorization: Bearer <token>`."
    ),
    responses={401: {"model": ErrorOut, "description": INVALID_CREDENTIALS}},
)
def login(
    body: LoginIn,
    settings: Annotated[Settings, Depends(get_settings)],
    clock: Annotated[Callable[[], datetime], Depends(get_clock)],
) -> TokenOut:
    """Issue an access token when the credentials match the configured administrator."""
    if not credentials_match(body.username, body.password, settings):
        raise unauthorized(INVALID_CREDENTIALS)
    token = create_token(body.username, settings, clock())
    return TokenOut(access_token=token, expires_in=settings.token_minutes * 60)
