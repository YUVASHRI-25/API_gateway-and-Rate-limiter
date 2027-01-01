import sys
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

GATEWAY_DIR = str(Path(__file__).resolve().parents[1] / "backend" / "gateway")
if GATEWAY_DIR not in sys.path:
    sys.path.insert(0, GATEWAY_DIR)

from app.abuse_blocker import AbuseBlocker  # noqa: E402


@pytest.mark.asyncio
async def test_is_blocked_with_ttl():
    blocker = AbuseBlocker()
    mock_redis = MagicMock()
    mock_redis.ttl = AsyncMock(side_effect=[-2, 240])

    with patch("app.abuse_blocker.redis_manager.client", mock_redis):
        not_blocked = await blocker.is_blocked(101, "product")
        assert not_blocked.blocked is False

        blocked = await blocker.is_blocked(101, "product")
        assert blocked.blocked is True
        assert blocked.retry_after == 240


@pytest.mark.asyncio
async def test_record_violation_threshold_and_block():
    blocker = AbuseBlocker()
    mock_script = AsyncMock(side_effect=[[0, 2, 0], [1, 5, 300]])
    mock_redis = MagicMock()
    mock_redis.register_script = MagicMock(return_value=mock_script)

    with patch("app.abuse_blocker.redis_manager.client", mock_redis):
        below = await blocker.record_violation(101)
        assert below.blocked is False

        at_threshold = await blocker.record_violation(101)
        assert at_threshold.blocked is True
        assert at_threshold.retry_after == 300


@pytest.mark.asyncio
async def test_unblock_and_violation_count():
    blocker = AbuseBlocker()
    mock_redis = MagicMock()
    mock_redis.delete = AsyncMock(return_value=1)
    mock_redis.get = AsyncMock(side_effect=["3", None])

    with patch("app.abuse_blocker.redis_manager.client", mock_redis):
        assert await blocker.unblock_user(101) is True
        assert await blocker.get_violation_count(101) == 3
        assert await blocker.get_violation_count(101) == 0


@pytest.mark.asyncio
async def test_abuse_blocker_redis_failure_handling():
    blocker = AbuseBlocker()
    mock_redis = MagicMock()
    mock_redis.ttl = AsyncMock(side_effect=ConnectionError("Redis down"))

    with (
        patch("app.abuse_blocker.redis_manager.client", mock_redis),
        patch("app.abuse_blocker.settings.RATE_LIMIT_FAIL_MODE", "fail-open"),
    ):
        res_product = await blocker.is_blocked(101, "product")
        assert res_product.blocked is False
        assert res_product.fail_closed is False

        # Payment must fail-closed when Redis is unreachable
        res_payment = await blocker.is_blocked(101, "payment")
        assert res_payment.blocked is True
        assert res_payment.fail_closed is True
