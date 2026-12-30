from datetime import datetime, timedelta, timezone

import jwt
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from app.config import settings
from app.db import db_manager

bearer_scheme = HTTPBearer(auto_error=False)
auth_router = APIRouter(prefix="/auth", tags=["auth"])


class AuthenticatedUser(BaseModel):
    user_id: int
    username: str
    plan_id: int
    plan_name: str


class TokenRequest(BaseModel):
    user_id: int | None = None
    email: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: AuthenticatedUser


def create_access_token(user: AuthenticatedUser) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "user_id": user.user_id,
        "username": user.username,
        "plan_id": user.plan_id,
        "plan_name": user.plan_name,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(minutes=settings.JWT_EXPIRE_MINUTES)).timestamp()),
    }
    return jwt.encode(payload, settings.JWT_SECRET, algorithm=settings.JWT_ALGORITHM)


def decode_access_token(token: str) -> AuthenticatedUser:
    try:
        payload = jwt.decode(
            token,
            settings.JWT_SECRET,
            algorithms=[settings.JWT_ALGORITHM],
            options={"require": ["user_id", "username", "plan_id", "plan_name", "iat", "exp"]},
        )
        return AuthenticatedUser(
            user_id=int(payload["user_id"]),
            username=str(payload["username"]),
            plan_id=int(payload["plan_id"]),
            plan_name=str(payload["plan_name"]),
        )
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except (jwt.InvalidTokenError, KeyError, ValueError, TypeError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> AuthenticatedUser:
    if credentials is None or credentials.scheme.lower() != "bearer" or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return decode_access_token(credentials.credentials)


@auth_router.post("/token", response_model=TokenResponse)
async def issue_dev_token(body: TokenRequest):
    """Development/testing endpoint only. Production must verify credentials."""
    if body.user_id is None and not body.email:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide either user_id or email",
        )
    if db_manager.pool is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable",
        )

    query = """
        SELECT u.user_id, u.username, u.plan_id, p.plan_name
        FROM users u
        JOIN subscription_plans p ON u.plan_id = p.plan_id
        WHERE ($1::bigint IS NOT NULL AND u.user_id = $1)
           OR ($2::text IS NOT NULL AND u.email = $2)
        LIMIT 1
    """
    async with db_manager.pool.acquire() as conn:
        row = await conn.fetchrow(query, body.user_id, body.email)

    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    user = AuthenticatedUser(
        user_id=row["user_id"],
        username=row["username"],
        plan_id=row["plan_id"],
        plan_name=row["plan_name"],
    )
    token = create_access_token(user)
    return TokenResponse(
        access_token=token,
        expires_in=settings.JWT_EXPIRE_MINUTES * 60,
        user=user,
    )


@auth_router.get("/me", response_model=AuthenticatedUser)
async def read_current_user(current_user: AuthenticatedUser = Depends(get_current_user)):
    return current_user
