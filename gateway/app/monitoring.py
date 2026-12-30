import asyncio
import logging
from collections import defaultdict
from dataclasses import dataclass
from typing import Any

from app.config import settings
from app.db import db_manager

logger = logging.getLogger(__name__)


@dataclass
class RequestLogEntry:
    user_id: int | None
    service_id: int | None
    status_code: int
    response_time_ms: float


class MonitoringService:
    """Async request log batcher and live/historical metrics collector."""

    def __init__(self, batch_size: int = 50, flush_interval: float = 2.0) -> None:
        self._queue: asyncio.Queue[RequestLogEntry] = asyncio.Queue(maxsize=5000)
        self._batch_size = batch_size
        self._flush_interval = flush_interval
        self._worker_task: asyncio.Task | None = None
        self._running = False

        # Live per-instance metrics
        self.total_requests: int = 0
        self.total_response_time_ms: float = 0.0
        self.rate_limited_count: int = 0
        self.abuse_blocked_count: int = 0
        self.status_counts: dict[str, int] = defaultdict(int)

    def start(self) -> None:
        if self._worker_task is None or self._worker_task.done():
            self._running = True
            self._worker_task = asyncio.create_task(self._worker_loop())

    async def stop(self) -> None:
        self._running = False
        if self._worker_task is not None:
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass
            self._worker_task = None
        await self._drain_and_flush()

    def record_request(
        self,
        user_id: int | None,
        service_id: int | None,
        status_code: int,
        response_time_ms: float,
        rate_limited: bool = False,
        abuse_blocked: bool = False,
    ) -> None:
        self.total_requests += 1
        self.total_response_time_ms += response_time_ms
        self.status_counts[str(status_code)] += 1
        if rate_limited:
            self.rate_limited_count += 1
        if abuse_blocked:
            self.abuse_blocked_count += 1

        entry = RequestLogEntry(
            user_id=user_id,
            service_id=service_id,
            status_code=status_code,
            response_time_ms=response_time_ms,
        )
        try:
            self._queue.put_nowait(entry)
        except asyncio.QueueFull:
            logger.warning("Monitoring log queue full; dropping request log entry.")

    async def _worker_loop(self) -> None:
        while self._running:
            try:
                await asyncio.sleep(self._flush_interval)
                await self._drain_and_flush()
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.warning("Monitoring worker error: %s", exc)

    async def _drain_and_flush(self) -> None:
        batch: list[RequestLogEntry] = []
        while not self._queue.empty() and len(batch) < self._batch_size:
            try:
                batch.append(self._queue.get_nowait())
            except asyncio.QueueEmpty:
                break

        if not batch or db_manager.pool is None:
            return

        records = [
            (e.user_id, e.service_id, e.status_code, e.response_time_ms)
            for e in batch
        ]
        try:
            async with db_manager.pool.acquire() as conn:
                await conn.executemany(
                    """
                    INSERT INTO request_logs (user_id, service_id, status_code, response_time_ms)
                    VALUES ($1, $2, $3, $4)
                    """,
                    records,
                )
        except Exception as exc:
            logger.warning("Failed to flush %d request logs to PostgreSQL: %s", len(records), exc)

    async def get_metrics(self) -> dict[str, Any]:
        avg_live_ms = (
            round(self.total_response_time_ms / self.total_requests, 2)
            if self.total_requests > 0
            else 0.0
        )

        historical: dict[str, Any] = {
            "total_requests": 0,
            "avg_response_time_ms": 0.0,
            "rate_limited_429_count": 0,
            "by_service": [],
        }

        if db_manager.pool is not None:
            try:
                async with db_manager.pool.acquire() as conn:
                    summary = await conn.fetchrow(
                        """
                        SELECT
                            COUNT(*)::bigint AS total_requests,
                            COALESCE(ROUND(AVG(response_time_ms)::numeric, 2), 0) AS avg_ms,
                            COUNT(*) FILTER (WHERE status_code = 429)::bigint AS rate_limited_count
                        FROM request_logs
                        """
                    )
                    by_service_rows = await conn.fetch(
                        """
                        SELECT
                            s.service_name,
                            COUNT(l.log_id)::bigint AS requests,
                            COALESCE(ROUND(AVG(l.response_time_ms)::numeric, 2), 0) AS avg_ms,
                            COUNT(*) FILTER (WHERE l.status_code = 429)::bigint AS blocked_429
                        FROM api_services s
                        LEFT JOIN request_logs l ON s.service_id = l.service_id
                        GROUP BY s.service_name
                        ORDER BY s.service_name
                        """
                    )
                if summary is not None:
                    historical["total_requests"] = int(summary["total_requests"])
                    historical["avg_response_time_ms"] = float(summary["avg_ms"])
                    historical["rate_limited_429_count"] = int(summary["rate_limited_count"])
                historical["by_service"] = [
                    {
                        "service_name": r["service_name"],
                        "requests": int(r["requests"]),
                        "avg_response_time_ms": float(r["avg_ms"]),
                        "blocked_429": int(r["blocked_429"]),
                    }
                    for r in by_service_rows
                ]
            except Exception as exc:
                logger.warning("Failed to query historical metrics: %s", exc)

        return {
            "instance_id": settings.INSTANCE_ID,
            "live": {
                "total_requests": self.total_requests,
                "avg_response_time_ms": avg_live_ms,
                "rate_limited_count": self.rate_limited_count,
                "abuse_blocked_count": self.abuse_blocked_count,
                "status_counts": dict(self.status_counts),
                "queued_logs": self._queue.qsize(),
            },
            "historical": historical,
        }


monitoring = MonitoringService()
