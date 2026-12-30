from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI

from app.admin_routes import admin_router
from app.auth import auth_router
from app.config import settings
from app.db import db_manager
from app.monitoring import monitoring
from app.redis_manager import redis_manager
from app.router import api_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db_manager.init_db()
    await redis_manager.init_redis()
    monitoring.start()
    app.state.http_client = httpx.AsyncClient(
        timeout=httpx.Timeout(15.0, connect=5.0),
    )
    try:
        yield
    finally:
        await app.state.http_client.aclose()
        await monitoring.stop()
        await redis_manager.close_redis()
        await db_manager.close_db()


app = FastAPI(
    title="API Gateway & Rate Limiter",
    version="1.0.0",
    lifespan=lifespan,
)
app.include_router(auth_router)
app.include_router(admin_router)
app.include_router(api_router)


@app.get("/health")
async def health():
    pg_ok = await db_manager.check_health()
    redis_ok = await redis_manager.check_health()
    overall = "healthy" if (pg_ok and redis_ok) else "degraded"
    return {
        "status": overall,
        "instance_id": settings.INSTANCE_ID,
        "postgres": "up" if pg_ok else "down",
        "redis": "up" if redis_ok else "down",
    }
