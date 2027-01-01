import asyncio
import logging
import time
from typing import Any

import asyncpg

from app.config import settings

logger = logging.getLogger(__name__)


class DatabaseManager:
    """Manages the asyncpg pool and TTL-cached gateway configuration."""

    def __init__(self) -> None:
        self.pool: asyncpg.Pool | None = None
        self._services_cache: dict[str, dict[str, Any]] = {}
        self._policies_cache: dict[tuple[int, int], dict[str, Any]] = {}
        self._plans_cache: dict[int, dict[str, Any]] = {}
        self._cache_loaded_at: float = 0.0
        self._refresh_lock = asyncio.Lock()
        self._pool_lock = asyncio.Lock()

    async def _ensure_pool(self) -> bool:
        if self.pool is not None:
            return True
        async with self._pool_lock:
            if self.pool is not None:
                return True
            try:
                self.pool = await asyncpg.create_pool(
                    dsn=settings.DATABASE_URL,
                    min_size=2,
                    max_size=10,
                )
                return True
            except Exception as exc:
                logger.warning("Failed to connect to PostgreSQL: %s", exc)
                return False

    async def init_db(self) -> None:
        if await self._ensure_pool():
            try:
                await self.refresh_config_cache(force=True)
            except Exception as exc:
                logger.warning("Initial config cache load failed: %s", exc)

    async def close_db(self) -> None:
        if self.pool is not None:
            await self.pool.close()
            self.pool = None

    async def check_health(self) -> bool:
        if not await self._ensure_pool() or self.pool is None:
            return False
        try:
            async with self.pool.acquire() as conn:
                await conn.fetchval("SELECT 1")
            return True
        except Exception as exc:
            logger.warning("PostgreSQL healthcheck failed: %s", exc)
            return False

    def _is_cache_valid(self) -> bool:
        if self._cache_loaded_at == 0.0:
            return False
        return (time.monotonic() - self._cache_loaded_at) < settings.CONFIG_CACHE_TTL_SECONDS

    async def refresh_config_cache(self, force: bool = False) -> None:
        if not force and self._is_cache_valid():
            return

        async with self._refresh_lock:
            if not force and self._is_cache_valid():
                return

            if not await self._ensure_pool() or self.pool is None:
                if self._cache_loaded_at > 0.0:
                    logger.warning("DB pool unavailable; serving stale cached configuration.")
                    return
                raise RuntimeError("Database pool is not initialized.")

            try:
                async with self.pool.acquire() as conn:
                    service_rows = await conn.fetch(
                        "SELECT service_id, service_name, base_url, is_active FROM api_services"
                    )
                    policy_rows = await conn.fetch(
                        """
                        SELECT policy_id, plan_id, service_id, algorithm,
                               request_limit, window_seconds, is_active
                        FROM rate_limit_policies
                        """
                    )
                    plan_rows = await conn.fetch(
                        "SELECT plan_id, plan_name, request_limit, window_seconds FROM subscription_plans"
                    )

                self._services_cache = {
                    row["service_name"]: dict(row) for row in service_rows
                }
                self._policies_cache = {
                    (row["plan_id"], row["service_id"]): dict(row) for row in policy_rows
                }
                self._plans_cache = {
                    row["plan_id"]: dict(row) for row in plan_rows
                }
                self._cache_loaded_at = time.monotonic()
            except Exception as exc:
                if self._cache_loaded_at > 0.0:
                    logger.warning(
                        "Failed to refresh config from PostgreSQL (%s); using cached config.", exc
                    )
                    return
                raise

    async def get_service(self, service_name: str) -> dict[str, Any] | None:
        await self.refresh_config_cache()
        return self._services_cache.get(service_name)

    async def get_policy(self, plan_id: int, service_id: int) -> dict[str, Any] | None:
        await self.refresh_config_cache()
        return self._policies_cache.get((plan_id, service_id))

    async def get_plan(self, plan_id: int) -> dict[str, Any] | None:
        await self.refresh_config_cache()
        return self._plans_cache.get(plan_id)

    def invalidate_cache(self) -> None:
        self._cache_loaded_at = 0.0


db_manager = DatabaseManager()
