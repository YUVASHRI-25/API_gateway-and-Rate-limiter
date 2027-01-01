import logging
from dataclasses import dataclass

from app.config import settings
from app.redis_manager import redis_manager

logger = logging.getLogger(__name__)

# Atomic violation counter + threshold check + temporary block
_VIOLATION_LUA = """
local viol_key = KEYS[1]
local block_key = KEYS[2]
local threshold = tonumber(ARGV[1])
local window_seconds = tonumber(ARGV[2])
local block_duration = tonumber(ARGV[3])

local count = redis.call("INCR", viol_key)
if count == 1 then
    redis.call("EXPIRE", viol_key, window_seconds)
end

if count >= threshold then
    redis.call("SET", block_key, "1", "EX", block_duration)
    redis.call("DEL", viol_key)
    return {1, count, block_duration}
end

return {0, count, 0}
"""


@dataclass
class BlockStatus:
    blocked: bool
    retry_after: int = 0
    reason: str | None = None
    fail_closed: bool = False


class AbuseBlocker:
    """Tracks repeated rate-limit violations in Redis and applies temporary TTL bans."""

    def _block_key(self, user_id: int) -> str:
        return f"abuse:blocked:user:{user_id}"

    def _violation_key(self, user_id: int) -> str:
        return f"abuse:violations:user:{user_id}"

    def _handle_redis_failure(self, service_name: str) -> BlockStatus:
        is_payment = service_name.lower() == "payment"
        fail_closed = is_payment or settings.RATE_LIMIT_FAIL_MODE.lower() == "fail-closed"
        if fail_closed:
            return BlockStatus(
                blocked=True,
                retry_after=settings.ABUSE_BLOCK_DURATION_SECONDS,
                reason="Abuse check unavailable (fail-closed)",
                fail_closed=True,
            )
        return BlockStatus(blocked=False)

    async def is_blocked(self, user_id: int, service_name: str = "") -> BlockStatus:
        if redis_manager.client is None:
            return self._handle_redis_failure(service_name)

        try:
            key = self._block_key(user_id)
            ttl = await redis_manager.client.ttl(key)
            if ttl and ttl > 0:
                return BlockStatus(
                    blocked=True,
                    retry_after=int(ttl),
                    reason="Temporarily blocked due to repeated rate-limit violations",
                )
            return BlockStatus(blocked=False)
        except Exception as exc:
            logger.warning("Abuse block check failed for user=%s (%s)", user_id, exc)
            return self._handle_redis_failure(service_name)

    async def record_violation(self, user_id: int) -> BlockStatus:
        if redis_manager.client is None:
            return BlockStatus(blocked=False)

        try:
            script = redis_manager.client.register_script(_VIOLATION_LUA)
            res = await script(
                keys=[self._violation_key(user_id), self._block_key(user_id)],
                args=[
                    settings.ABUSE_VIOLATION_THRESHOLD,
                    settings.ABUSE_VIOLATION_WINDOW_SECONDS,
                    settings.ABUSE_BLOCK_DURATION_SECONDS,
                ],
            )
            newly_blocked = int(res[0]) == 1
            block_ttl = int(res[2])
            if newly_blocked:
                logger.warning(
                    "User %s temporarily blocked for %ss after %s violations",
                    user_id,
                    block_ttl,
                    settings.ABUSE_VIOLATION_THRESHOLD,
                )
                return BlockStatus(
                    blocked=True,
                    retry_after=block_ttl,
                    reason="Temporarily blocked due to repeated rate-limit violations",
                )
            return BlockStatus(blocked=False)
        except Exception as exc:
            logger.warning("Failed to record abuse violation for user=%s (%s)", user_id, exc)
            return BlockStatus(blocked=False)

    async def unblock_user(self, user_id: int) -> bool:
        if redis_manager.client is None:
            return False
        try:
            deleted = await redis_manager.client.delete(
                self._block_key(user_id),
                self._violation_key(user_id),
            )
            return deleted > 0
        except Exception as exc:
            logger.warning("Failed to unblock user=%s (%s)", user_id, exc)
            return False

    async def get_violation_count(self, user_id: int) -> int:
        if redis_manager.client is None:
            return 0
        try:
            val = await redis_manager.client.get(self._violation_key(user_id))
            return int(val) if val is not None else 0
        except Exception as exc:
            logger.warning("Failed to get violation count for user=%s (%s)", user_id, exc)
            return 0


abuse_blocker = AbuseBlocker()
