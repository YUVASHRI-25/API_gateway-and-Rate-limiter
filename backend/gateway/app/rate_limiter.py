import logging
import time
from dataclasses import dataclass
from uuid import uuid4

from app.config import settings
from app.db import db_manager
from app.redis_manager import redis_manager

logger = logging.getLogger(__name__)


@dataclass
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    retry_after: int
    algorithm: str
    fail_closed: bool = False


class RateLimiter:
    """Resolves rate-limit policies and executes atomic Redis checks."""

    async def _resolve_policy(
        self, plan_id: int, service_id: int
    ) -> tuple[str, int, int]:
        policy = await db_manager.get_policy(plan_id, service_id)
        if policy and policy.get("is_active", True):
            return (
                str(policy["algorithm"]),
                int(policy["request_limit"]),
                int(policy["window_seconds"]),
            )

        plan = await db_manager.get_plan(plan_id)
        if plan:
            return (
                "token_bucket",
                int(plan["request_limit"]),
                int(plan["window_seconds"]),
            )

        return ("token_bucket", 5, 60)

    def _handle_redis_failure(
        self, service_name: str, algorithm: str, limit: int, window_seconds: int
    ) -> RateLimitResult:
        is_payment = service_name.lower() == "payment"
        fail_closed = is_payment or settings.RATE_LIMIT_FAIL_MODE.lower() == "fail-closed"
        if fail_closed:
            return RateLimitResult(
                allowed=False,
                limit=limit,
                remaining=0,
                retry_after=window_seconds,
                algorithm=algorithm,
                fail_closed=True,
            )
        return RateLimitResult(
            allowed=True,
            limit=limit,
            remaining=limit,
            retry_after=0,
            algorithm=algorithm,
            fail_closed=False,
        )

    async def check_rate_limit(
        self,
        user_id: int,
        plan_id: int,
        service_id: int,
        service_name: str,
    ) -> RateLimitResult:
        algorithm, limit, window_seconds = await self._resolve_policy(plan_id, service_id)
        now = time.time()

        try:
            if algorithm == "token_bucket":
                key = f"rate_limit:tb:{service_name}:user:{user_id}"
                res = await redis_manager.eval_script(
                    "token_bucket",
                    keys=[key],
                    args=[limit, window_seconds, now],
                )
            elif algorithm == "sliding_window":
                key = f"rate_limit:sw:{service_name}:user:{user_id}"
                member = f"{now}:{uuid4().hex}"
                res = await redis_manager.eval_script(
                    "sliding_window",
                    keys=[key],
                    args=[limit, window_seconds, now, member],
                )
            else:
                raise ValueError(f"Unsupported rate-limit algorithm: {algorithm}")

            allowed = int(res[0]) == 1
            remaining = max(0, int(res[1]))
            retry_after = max(0, int(res[2]))
            return RateLimitResult(
                allowed=allowed,
                limit=limit,
                remaining=remaining,
                retry_after=retry_after,
                algorithm=algorithm,
            )
        except ValueError:
            raise
        except Exception as exc:
            logger.warning(
                "Redis rate-limit check failed for user=%s service=%s (%s)",
                user_id,
                service_name,
                exc,
            )
            return self._handle_redis_failure(service_name, algorithm, limit, window_seconds)


rate_limiter = RateLimiter()
