import logging
import time
from uuid import uuid4

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse

from app.abuse_blocker import abuse_blocker
from app.auth import AuthenticatedUser, get_current_user
from app.config import settings
from app.db import db_manager
from app.monitoring import monitoring
from app.rate_limiter import rate_limiter

logger = logging.getLogger(__name__)

api_router = APIRouter(prefix="/api", tags=["gateway"])

SERVICE_PREFIX_MAP = {
    "users": "user",
    "products": "product",
    "orders": "order",
    "payments": "payment",
}

EXCLUDED_REQUEST_HEADERS = {"host", "content-length", "connection", "authorization"}
EXCLUDED_RESPONSE_HEADERS = {"content-length", "transfer-encoding", "connection"}


@api_router.api_route(
    "/{service_prefix}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
)
@api_router.api_route(
    "/{service_prefix}/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
)
async def proxy_request(
    service_prefix: str,
    request: Request,
    path: str = "",
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    request_id = request.headers.get("X-Request-ID") or uuid4().hex
    started_at = time.perf_counter()

    # 2. Service lookup
    service_name = SERVICE_PREFIX_MAP.get(service_prefix)
    if service_name is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown API route '/api/{service_prefix}'",
        )

    service = await db_manager.get_service(service_name)
    if service is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Service '{service_name}' not configured",
        )
    if not service.get("is_active", True):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=f"Service '{service_name}' is currently inactive",
        )

    service_id = int(service["service_id"])

    # 3. Abuse blocking check
    block_status = await abuse_blocker.is_blocked(current_user.user_id, service_name)
    if block_status.fail_closed:
        elapsed_ms = (time.perf_counter() - started_at) * 1000
        monitoring.record_request(current_user.user_id, service_id, 503, elapsed_ms)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": 503, "message": "Rate limiter unavailable"},
            headers={"X-Gateway-Instance": settings.INSTANCE_ID, "X-Request-ID": request_id},
        )
    if block_status.blocked:
        elapsed_ms = (time.perf_counter() - started_at) * 1000
        monitoring.record_request(
            current_user.user_id, service_id, 429, elapsed_ms, abuse_blocked=True
        )
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content={
                "status": 429,
                "message": block_status.reason or "Temporarily blocked due to abuse",
                "retry_after": block_status.retry_after,
            },
            headers={
                "Retry-After": str(block_status.retry_after),
                "X-Gateway-Instance": settings.INSTANCE_ID,
                "X-Request-ID": request_id,
            },
        )

    # 4. Rate-limit check
    rl = await rate_limiter.check_rate_limit(
        user_id=current_user.user_id,
        plan_id=current_user.plan_id,
        service_id=service_id,
        service_name=service_name,
    )
    if not rl.allowed:
        elapsed_ms = (time.perf_counter() - started_at) * 1000
        if rl.fail_closed:
            monitoring.record_request(current_user.user_id, service_id, 503, elapsed_ms)
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={"status": 503, "message": "Rate limiter unavailable"},
                headers={"X-Gateway-Instance": settings.INSTANCE_ID, "X-Request-ID": request_id},
            )
        await abuse_blocker.record_violation(current_user.user_id)
        monitoring.record_request(
            current_user.user_id, service_id, 429, elapsed_ms, rate_limited=True
        )
        return JSONResponse(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            content={
                "status": 429,
                "message": "Rate limit exceeded",
                "retry_after": rl.retry_after,
            },
            headers={
                "Retry-After": str(rl.retry_after),
                "X-RateLimit-Limit": str(rl.limit),
                "X-RateLimit-Remaining": "0",
                "X-Gateway-Instance": settings.INSTANCE_ID,
                "X-Request-ID": request_id,
            },
        )

    # 5. Forward request to upstream service
    base_url = str(service["base_url"]).rstrip("/")
    target_path = f"/{service_prefix}/{path}" if path else f"/{service_prefix}"
    target_url = f"{base_url}{target_path}"

    forward_headers = {
        k: v
        for k, v in request.headers.items()
        if k.lower() not in EXCLUDED_REQUEST_HEADERS
    }
    forward_headers["X-User-ID"] = str(current_user.user_id)
    forward_headers["X-Request-ID"] = request_id

    body = await request.body()
    http_client: httpx.AsyncClient = request.app.state.http_client

    try:
        upstream_resp = await http_client.request(
            method=request.method,
            url=target_url,
            params=request.query_params,
            content=body,
            headers=forward_headers,
        )
    except httpx.RequestError as exc:
        logger.warning("Upstream request failed (%s -> %s): %s", service_name, target_url, exc)
        elapsed_ms = (time.perf_counter() - started_at) * 1000
        monitoring.record_request(current_user.user_id, service_id, 503, elapsed_ms)
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": 503, "message": f"Upstream service '{service_name}' unavailable"},
            headers={"X-Gateway-Instance": settings.INSTANCE_ID, "X-Request-ID": request_id},
        )

    elapsed_ms = (time.perf_counter() - started_at) * 1000
    monitoring.record_request(current_user.user_id, service_id, upstream_resp.status_code, elapsed_ms)

    resp_headers = {
        k: v
        for k, v in upstream_resp.headers.items()
        if k.lower() not in EXCLUDED_RESPONSE_HEADERS
    }
    resp_headers["X-RateLimit-Limit"] = str(rl.limit)
    resp_headers["X-RateLimit-Remaining"] = str(rl.remaining)
    resp_headers["X-Gateway-Instance"] = settings.INSTANCE_ID
    resp_headers["X-Request-ID"] = request_id

    return Response(
        content=upstream_resp.content,
        status_code=upstream_resp.status_code,
        headers=resp_headers,
    )
