from typing import Literal

import asyncpg
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.abuse_blocker import abuse_blocker
from app.auth import AuthenticatedUser, get_current_user
from app.db import db_manager
from app.monitoring import monitoring

admin_router = APIRouter(prefix="/admin", tags=["admin"])


def require_admin(current_user: AuthenticatedUser = Depends(get_current_user)) -> AuthenticatedUser:
    if current_user.plan_name.lower() != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin plan required",
        )
    return current_user


class PolicyCreate(BaseModel):
    plan_id: int
    service_id: int
    algorithm: Literal["token_bucket", "sliding_window"]
    request_limit: int = Field(gt=0)
    window_seconds: int = Field(gt=0)
    is_active: bool = True


class PolicyUpdate(BaseModel):
    algorithm: Literal["token_bucket", "sliding_window"] | None = None
    request_limit: int | None = Field(default=None, gt=0)
    window_seconds: int | None = Field(default=None, gt=0)
    is_active: bool | None = None


@admin_router.get("/rate-limits")
async def list_rate_limits(_: AuthenticatedUser = Depends(require_admin)):
    if db_manager.pool is None:
        raise HTTPException(status_code=503, detail="Database unavailable")

    query = """
        SELECT p.policy_id, p.plan_id, sp.plan_name,
               p.service_id, s.service_name,
               p.algorithm, p.request_limit, p.window_seconds, p.is_active
        FROM rate_limit_policies p
        JOIN subscription_plans sp ON p.plan_id = sp.plan_id
        JOIN api_services s ON p.service_id = s.service_id
        ORDER BY p.plan_id, p.service_id
    """
    async with db_manager.pool.acquire() as conn:
        rows = await conn.fetch(query)
    return {"policies": [dict(r) for r in rows]}


@admin_router.post("/rate-limits", status_code=status.HTTP_201_CREATED)
async def create_rate_limit(
    payload: PolicyCreate,
    _: AuthenticatedUser = Depends(require_admin),
):
    if db_manager.pool is None:
        raise HTTPException(status_code=503, detail="Database unavailable")

    query = """
        INSERT INTO rate_limit_policies (plan_id, service_id, algorithm, request_limit, window_seconds, is_active)
        VALUES ($1, $2, $3, $4, $5, $6)
        RETURNING policy_id, plan_id, service_id, algorithm, request_limit, window_seconds, is_active
    """
    try:
        async with db_manager.pool.acquire() as conn:
            row = await conn.fetchrow(
                query,
                payload.plan_id,
                payload.service_id,
                payload.algorithm,
                payload.request_limit,
                payload.window_seconds,
                payload.is_active,
            )
    except asyncpg.UniqueViolationError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A policy for this plan_id and service_id already exists",
        )
    except asyncpg.ForeignKeyViolationError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid plan_id or service_id",
        )

    db_manager.invalidate_cache()
    return {"policy": dict(row)}


@admin_router.put("/rate-limits/{policy_id}")
async def update_rate_limit(
    policy_id: int,
    payload: PolicyUpdate,
    _: AuthenticatedUser = Depends(require_admin),
):
    if db_manager.pool is None:
        raise HTTPException(status_code=503, detail="Database unavailable")

    async with db_manager.pool.acquire() as conn:
        existing = await conn.fetchrow(
            "SELECT * FROM rate_limit_policies WHERE policy_id = $1",
            policy_id,
        )
        if existing is None:
            raise HTTPException(status_code=404, detail=f"Policy {policy_id} not found")

        row = await conn.fetchrow(
            """
            UPDATE rate_limit_policies
            SET algorithm      = $2,
                request_limit  = $3,
                window_seconds = $4,
                is_active      = $5
            WHERE policy_id = $1
            RETURNING policy_id, plan_id, service_id, algorithm, request_limit, window_seconds, is_active
            """,
            policy_id,
            payload.algorithm if payload.algorithm is not None else existing["algorithm"],
            payload.request_limit if payload.request_limit is not None else existing["request_limit"],
            payload.window_seconds if payload.window_seconds is not None else existing["window_seconds"],
            payload.is_active if payload.is_active is not None else existing["is_active"],
        )

    db_manager.invalidate_cache()
    return {"policy": dict(row)}


@admin_router.post("/unblock/{user_id}")
async def unblock_user(
    user_id: int,
    _: AuthenticatedUser = Depends(require_admin),
):
    removed = await abuse_blocker.unblock_user(user_id)
    return {
        "user_id": user_id,
        "unblocked": removed,
    }


@admin_router.get("/metrics")
async def get_metrics(_: AuthenticatedUser = Depends(require_admin)):
    return await monitoring.get_metrics()
