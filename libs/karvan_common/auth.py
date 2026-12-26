from dataclasses import dataclass
from datetime import timedelta
from typing import Callable
import uuid

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from karvan_common.timeutil import utcnow

AUDIENCE = "karvan-api"
ACCESS_TOKEN_TTL = 30 * 60
REFRESH_TOKEN_TTL = 7 * 24 * 60 * 60


class InvalidTokenError(Exception):
    pass


@dataclass(frozen=True)
class Principal:
    id: str
    email: str
    role: str


def make_token(
    user_id: str,
    email: str,
    role: str,
    *,
    secret: str,
    issuer: str,
    token_type: str = "access",
    ttl_seconds: int = ACCESS_TOKEN_TTL,
) -> str:
    now = utcnow()
    claims = {
        "sub": user_id,
        "email": email,
        "role": role,
        "type": token_type,
        "iss": issuer,
        "aud": AUDIENCE,
        "iat": now,
        "exp": now + timedelta(seconds=ttl_seconds),
        "jti": uuid.uuid4().hex,
    }
    return jwt.encode(claims, secret, algorithm="HS256")


def read_token(
    token: str,
    *,
    secret: str,
    issuer: str,
    expected_type: str = "access",
) -> Principal:
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=["HS256"],
            audience=AUDIENCE,
            issuer=issuer,
            options={"require": ["sub", "email", "role", "type", "iss", "aud", "exp", "iat"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidTokenError("The token is invalid or has expired") from exc
    if claims.get("type") != expected_type:
        raise InvalidTokenError("The token has the wrong purpose")
    if not claims.get("sub") or not claims.get("email"):
        raise InvalidTokenError("The token is missing required claims")
    return Principal(id=str(claims["sub"]), email=str(claims["email"]), role=str(claims["role"]))


bearer = HTTPBearer(auto_error=False)


def build_auth_dependencies(
    *,
    secret: str,
    issuer: str,
) -> tuple[Callable[..., Principal], Callable[..., Principal]]:
    def get_current_user(
        credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    ) -> Principal:
        if credentials is None:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Authentication is required",
                headers={"WWW-Authenticate": "Bearer"},
            )
        try:
            return read_token(credentials.credentials, secret=secret, issuer=issuer)
        except InvalidTokenError as exc:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail=str(exc),
                headers={"WWW-Authenticate": "Bearer"},
            ) from exc

    def require_admin(user: Principal = Depends(get_current_user)) -> Principal:
        if user.role != "admin":
            raise HTTPException(status_code=403, detail="Administrator access is required")
        return user

    return get_current_user, require_admin
