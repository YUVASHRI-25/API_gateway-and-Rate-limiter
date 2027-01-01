# API Gateway & Distributed Rate Limiter

A production-style **API Gateway and Rate Limiter** built with **Python + FastAPI**, **Redis** (atomic Lua scripts), **PostgreSQL**, **Nginx** load balancing, and a **React + TypeScript** engineering dashboard.

---

## Features

- **Reverse Proxy & Request Routing:** Routes `/api/users`, `/api/products`, `/api/orders`, and `/api/payments` to independent FastAPI backend services.
- **JWT Authentication:** Validates `Bearer` tokens via `PyJWT` (`user_id`, `username`, `plan_id`, `plan_name`, `iat`, `exp`) and forwards `X-User-ID` and `X-Request-ID` upstream.
- **Distributed Rate Limiting (Redis + Lua):**
  - **Token Bucket** (`token_bucket.lua`): Hash-based (`tokens`, `last_refill_time`), burst-friendly, dynamic `Retry-After` computed from time to refill 1 token.
  - **Sliding Window** (`sliding_window.lua`): Sorted Set with `<timestamp>:<unique_request_id>` members to avoid concurrent timestamp collisions, dynamic `Retry-After` from the oldest request in the window.
- **Temporary Abuse Blocking (`abuse_blocker.py`):** Atomically counts `429` violations in Redis and places repeat offenders on a temporary TTL blocklist (`ABUSE_VIOLATION_THRESHOLD`, `ABUSE_VIOLATION_WINDOW_SECONDS`, `ABUSE_BLOCK_DURATION_SECONDS`).
- **Load Balancing & High Availability:** Nginx round-robin load balances across 3 stateless Gateway instances (`gateway-1`, `gateway-2`, `gateway-3`) with passive health checks (`max_fails=3 fail_timeout=10s`), all sharing Redis and PostgreSQL.
- **Resilience & Failure Policies:**
  - Configurable `fail-open` / `fail-closed` on Redis outages; **`/api/payments` always enforces `fail-closed`** (`503`).
  - TTL-cached PostgreSQL configuration (`CONFIG_CACHE_TTL_SECONDS`) with `asyncio.Lock` stampede protection, automatic pool recovery, and stale-cache fallback.
- **Async Monitoring & Admin APIs:** Non-blocking `asyncio.Queue` batch-inserts request logs into PostgreSQL `request_logs`, alongside live + historical metrics and policy management endpoints.
- **React + TypeScript Dashboard:** In-memory dev JWT switcher, single/burst API tester, live header/instance inspection, and Admin policy/metrics panel.

---

## System Architecture & Request Lifecycle

```text
Client (Browser / API / Locust)
   │
   ▼
[ Nginx (:80) ]  ── Round-Robin + Passive Health Checks
   │
   ├──► gateway-1 (:8000) ─┐
   ├──► gateway-2 (:8000) ─┼──► [ Shared Redis (:6379) ]      (Rate Limits + Abuse Bans)
   └──► gateway-3 (:8000) ─┘──► [ Shared PostgreSQL (:5432) ] (Users, Plans, Policies, Logs)
          │
          ├──► user-service    (:8001)
          ├──► product-service (:8002)
          ├──► order-service   (:8003)
          └──► payment-service (:8004)
```

### Request Pipeline (`gateway/app/router.py`)
1. **JWT Authentication:** `get_current_user` validates the `Bearer` token (`401` on missing/expired/invalid).
2. **Service Lookup:** Resolves service config from the TTL-cached PostgreSQL loader (`404` if unknown, `503` if inactive).
3. **Abuse Block Check:** `abuse_blocker.is_blocked()` checks Redis TTL ban (`429` + `Retry-After`, or `503` on fail-closed).
4. **Rate Limit Check:** `rate_limiter.check_rate_limit()` runs the policy's Lua script (`token_bucket` or `sliding_window`). Exceeding the limit increments the abuse violation counter and returns `429` with `Retry-After` and `X-RateLimit-*` headers.
5. **Upstream Proxy:** Forwards method, query params, body, `X-User-ID`, and `X-Request-ID` via a shared `httpx.AsyncClient` (`503` if upstream is unreachable).
6. **Async Monitoring:** `monitoring.record_request()` enqueues the log entry into `asyncio.Queue` for batched PostgreSQL insertion without blocking the response.

---

## Database Schema & Seed Data (`postgres/init.sql`)

| Table | Purpose |
| :--- | :--- |
| `subscription_plans` | `Free` (5/60s), `Premium` (20/60s), `Admin` (100/60s) |
| `users` | Registered users (`user_id`, `username`, `email`, `plan_id`) |
| `api_services` | Connected services (`user`, `product`, `order`, `payment`) |
| `rate_limit_policies` | Per-`(plan_id, service_id)` algorithm (`token_bucket` / `sliding_window`), limit, and window |
| `request_logs` | Historical request metrics (`user_id`, `service_id`, `status_code`, `response_time_ms`, `created_at`) |

### Seeded Test Users
| `user_id` | Username | Email | Plan |
| :--- | :--- | :--- | :--- |
| `101` | `Arun` | `arun@example.com` | `Free` |
| `102` | `Priya` | `priya@example.com` | `Premium` |
| `103` | `Ravi` | `ravi@example.com` | `Free` |
| `104` | `AdminUser` | `admin@example.com` | `Admin` |

*(Payment routes are configured with stricter limits across all plans: Free `2/60s`, Premium `10/60s`, Admin `30/60s`.)*

---

## Project Structure

```text
e:\SYSTEM_DESIGN/
├── docker-compose.yml              # Nginx, Gateway x3, 4 Services, Redis, Postgres
├── .env.example                    # Environment variable template
├── .gitignore
├── README.md
├── start_all.ps1                   # Local (non-Docker) PowerShell launcher
├── frontend/                       # React 18 + TypeScript + Vite dashboard (:5173)
├── backend/
│   ├── nginx/
│   │   └── nginx.conf              # Round-robin upstream across gateway-1..3
│   ├── postgres/
│   │   ├── init.sql                # Schema, indexes, and idempotent seed data
│   │   └── local_setup.sql         # Localhost base_url overrides for non-Docker runs
│   ├── gateway/
│   │   ├── Dockerfile
│   │   ├── requirements.txt
│   │   └── app/
│   │       ├── main.py             # FastAPI app, lifespan, /health
│   │       ├── config.py           # pydantic-settings configuration
│   │       ├── db.py               # asyncpg pool + TTL config cache
│   │       ├── redis_manager.py    # redis.asyncio client + Lua loader
│   │       ├── auth.py             # PyJWT validation + dev /auth/token
│   │       ├── rate_limiter.py     # Token Bucket & Sliding Window + fail-open/closed
│   │       ├── abuse_blocker.py    # Atomic violation tracking + TTL bans
│   │       ├── router.py           # Reverse proxy & pipeline
│   │       ├── monitoring.py       # Async log batcher + metrics aggregation
│   │       ├── admin_routes.py     # Admin policy & metrics endpoints
│   │       └── lua/
│   │           ├── token_bucket.lua
│   │           └── sliding_window.lua
│   └── services/
│       ├── user_service/           # FastAPI service (:8001)
│       ├── product_service/        # FastAPI service (:8002)
│       ├── order_service/          # FastAPI service (:8003)
│       └── payment_service/        # FastAPI service (:8004)
└── tests/
    ├── test_rate_limiter.py        # Pytest unit tests (RateLimiter)
    ├── test_abuse_blocker.py       # Pytest unit tests (AbuseBlocker)
    └── locustfile.py               # Locust load test
```

---

## API Reference

### Gateway & Auth
| Method | Endpoint | Auth | Description |
| :--- | :--- | :--- | :--- |
| `GET` | `/health` | Public | Gateway instance ID + PostgreSQL & Redis status |
| `POST` | `/auth/token` | Public (Dev Only) | Issue JWT for `user_id` or `email` |
| `GET` | `/auth/me` | Bearer JWT | Return decoded user claims |
| `ANY` | `/api/users[/{path}]` | Bearer JWT | Proxy to `user-service` |
| `ANY` | `/api/products[/{path}]` | Bearer JWT | Proxy to `product-service` |
| `ANY` | `/api/orders[/{path}]` | Bearer JWT | Proxy to `order-service` |
| `ANY` | `/api/payments[/{path}]` | Bearer JWT | Proxy to `payment-service` (always fail-closed) |

### Admin Endpoints (`plan_name == "Admin"` required)
| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/admin/rate-limits` | List all rate-limit policies |
| `POST` | `/admin/rate-limits` | Create a policy and invalidate gateway cache |
| `PUT` | `/admin/rate-limits/{policy_id}` | Update a policy and invalidate gateway cache |
| `POST` | `/admin/unblock/{user_id}` | Remove temporary abuse block for a user |
| `GET` | `/admin/metrics` | View live instance + historical PostgreSQL metrics |

### Response Headers
- Allowed requests: `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-Gateway-Instance`, `X-Request-ID`
- Rejected (`429`): `Retry-After`, `X-RateLimit-Limit`, `X-RateLimit-Remaining: 0`, `X-Gateway-Instance`, `X-Request-ID`

---

## Running the Project

### Option A: Docker Compose (Recommended)
1. Copy `.env.example` to `.env` (optional; defaults are configured in `docker-compose.yml`).
2. Start the full stack (Nginx, 3 Gateways, 4 Services, Redis, PostgreSQL):
   ```powershell
   docker compose up -d --build
   ```
3. Verify health through Nginx:
   ```powershell
   curl http://localhost:80/health
   ```
4. Stop all containers when done:
   ```powershell
   docker compose down
   ```

### Option B: Local Run (Without Docker)
1. Ensure **PostgreSQL** (`localhost:5432`) and **Redis** (`localhost:6379`) are running.
2. Create `gateway_user` / `api_gateway` and apply `backend/postgres/init.sql` followed by `backend/postgres/local_setup.sql`.
3. Create the Python 3.13 virtual environment and install dependencies:
   ```powershell
   C:\Users\yuvas\.anaconda5\python.exe -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r backend/gateway/requirements.txt
   ```
4. Launch all 4 services (`8001`–`8004`) and the Gateway (`8000`):
   ```powershell
   .\start_all.ps1
   ```
   *(If running `frontend/` against port `8000` instead of Nginx `:80`, update the proxy target in `frontend/vite.config.ts` to `http://localhost:8000`.)*

### React Dashboard (`frontend/`)
```powershell
cd frontend
npm install
npm run dev
```
Open `http://localhost:5173/`.

---

## Testing

### Unit Tests (Pytest — Mocked Postgres & Redis)
```powershell
.\.venv\Scripts\python.exe -m pip install pytest pytest-asyncio
.\.venv\Scripts\python.exe -m pytest tests/ -v
```

### Load Testing (Locust — Against Running Stack)
```powershell
.\.venv\Scripts\python.exe -m pip install locust
.\.venv\Scripts\python.exe -m locust -f tests/locustfile.py --host=http://localhost:80
```
Open `http://localhost:8089/` to configure users and spawn rate.
