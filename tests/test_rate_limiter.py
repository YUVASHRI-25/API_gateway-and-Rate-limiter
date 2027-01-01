import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

# Allow importing gateway `app` package when running pytest from project root
GATEWAY_DIR = str(Path(__file__).resolve().parents[1] / "backend" / "gateway")
if GATEWAY_DIR not in sys.path:
    sys.path.insert(0, GATEWAY_DIR)

from app.rate_limiter import RateLimiter  # noqa: E402


@pytest.mark.asyncio
async def test_token_bucket_allow_and_block():
    limiter = RateLimiter()
    policy = {"algorithm": "token_bucket", "request_limit": 5, "window_seconds": 60, "is_active": True}

    with (
        patch("app.rate_limiter.db_manager.get_policy", new=AsyncMock(return_value=policy)),
        patch("app.rate_limiter.redis_manager.eval_script", new=AsyncMock(return_value=[1, 4, 0])),
    ):
        res = await limiter.check_rate_limit(user_id=101, plan_id=1, service_id=2, service_name="product")
        assert res.allowed is True
        assert res.limit == 5
        assert res.remaining == 4
        assert res.retry_after == 0
        assert res.algorithm == "token_bucket"

    with (
        patch("app.rate_limiter.db_manager.get_policy", new=AsyncMock(return_value=policy)),
        patch("app.rate_limiter.redis_manager.eval_script", new=AsyncMock(return_value=[0, 0, 12])),
    ):
        res = await limiter.check_rate_limit(user_id=101, plan_id=1, service_id=2, service_name="product")
        assert res.allowed is False
        assert res.remaining == 0
        assert res.retry_after == 12
        assert res.fail_closed is False


@pytest.mark.asyncio
async def test_sliding_window_allow_block_and_unique_member():
    limiter = RateLimiter()
    policy = {"algorithm": "sliding_window", "request_limit": 5, "window_seconds": 60, "is_active": True}
    eval_mock = AsyncMock(return_value=[1, 2, 0])

    with (
        patch("app.rate_limiter.db_manager.get_policy", new=AsyncMock(return_value=policy)),
        patch("app.rate_limiter.redis_manager.eval_script", new=eval_mock),
    ):
        res = await limiter.check_rate_limit(user_id=101, plan_id=1, service_id=3, service_name="order")
        assert res.allowed is True
        assert res.remaining == 2
        assert res.algorithm == "sliding_window"
        # Verify unique member format "<timestamp>:<uuid>" was passed as 4th arg
        _, kwargs = eval_mock.call_args
        member = kwargs["args"][3]
        assert ":" in member

    with (
        patch("app.rate_limiter.db_manager.get_policy", new=AsyncMock(return_value=policy)),
        patch("app.rate_limiter.redis_manager.eval_script", new=AsyncMock(return_value=[0, 0, 18])),
    ):
        res = await limiter.check_rate_limit(user_id=101, plan_id=1, service_id=3, service_name="order")
        assert res.allowed is False
        assert res.remaining == 0
        assert res.retry_after == 18


@pytest.mark.asyncio
async def test_redis_failure_fail_open_and_fail_closed():
    limiter = RateLimiter()
    policy = {"algorithm": "token_bucket", "request_limit": 5, "window_seconds": 60, "is_active": True}

    with (
        patch("app.rate_limiter.db_manager.get_policy", new=AsyncMock(return_value=policy)),
        patch("app.rate_limiter.redis_manager.eval_script", new=AsyncMock(side_effect=ConnectionError("Redis down"))),
        patch("app.rate_limiter.settings.RATE_LIMIT_FAIL_MODE", "fail-open"),
    ):
        res_product = await limiter.check_rate_limit(101, 1, 2, "product")
        assert res_product.allowed is True
        assert res_product.fail_closed is False

        # Payment must ALWAYS fail-closed even when global mode is fail-open
        res_payment = await limiter.check_rate_limit(101, 1, 4, "payment")
        assert res_payment.allowed is False
        assert res_payment.fail_closed is True

    with (
        patch("app.rate_limiter.db_manager.get_policy", new=AsyncMock(return_value=policy)),
        patch("app.rate_limiter.redis_manager.eval_script", new=AsyncMock(side_effect=ConnectionError("Redis down"))),
        patch("app.rate_limiter.settings.RATE_LIMIT_FAIL_MODE", "fail-closed"),
    ):
        res_product_closed = await limiter.check_rate_limit(101, 1, 2, "product")
        assert res_product_closed.allowed is False
        assert res_product_closed.fail_closed is True
