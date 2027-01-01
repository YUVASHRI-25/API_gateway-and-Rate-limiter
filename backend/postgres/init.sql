-- ============================================================
-- API Gateway & Rate Limiter - PostgreSQL Schema & Seed Data
-- ============================================================

-- 1. Subscription Plans
CREATE TABLE IF NOT EXISTS subscription_plans (
    plan_id        BIGSERIAL PRIMARY KEY,
    plan_name      VARCHAR(50) NOT NULL UNIQUE,
    request_limit  INT NOT NULL CHECK (request_limit > 0),
    window_seconds INT NOT NULL CHECK (window_seconds > 0)
);

-- 2. Users
CREATE TABLE IF NOT EXISTS users (
    user_id    BIGSERIAL PRIMARY KEY,
    username   VARCHAR(100) NOT NULL,
    email      VARCHAR(255) NOT NULL UNIQUE,
    plan_id    BIGINT NOT NULL REFERENCES subscription_plans(plan_id) ON UPDATE CASCADE ON DELETE RESTRICT,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);

-- 3. API Services
CREATE TABLE IF NOT EXISTS api_services (
    service_id   BIGSERIAL PRIMARY KEY,
    service_name VARCHAR(50) NOT NULL UNIQUE,
    base_url     VARCHAR(255) NOT NULL,
    is_active    BOOLEAN NOT NULL DEFAULT TRUE
);

-- 4. Rate Limit Policies
CREATE TABLE IF NOT EXISTS rate_limit_policies (
    policy_id      BIGSERIAL PRIMARY KEY,
    plan_id        BIGINT NOT NULL REFERENCES subscription_plans(plan_id) ON UPDATE CASCADE ON DELETE CASCADE,
    service_id     BIGINT NOT NULL REFERENCES api_services(service_id) ON UPDATE CASCADE ON DELETE CASCADE,
    algorithm      VARCHAR(20) NOT NULL CHECK (algorithm IN ('token_bucket', 'sliding_window')),
    request_limit  INT NOT NULL CHECK (request_limit > 0),
    window_seconds INT NOT NULL CHECK (window_seconds > 0),
    is_active      BOOLEAN NOT NULL DEFAULT TRUE,
    CONSTRAINT uq_policy_plan_service UNIQUE (plan_id, service_id)
);

CREATE INDEX IF NOT EXISTS idx_policies_plan_id ON rate_limit_policies(plan_id);
CREATE INDEX IF NOT EXISTS idx_policies_service_id ON rate_limit_policies(service_id);

-- 5. Request Logs
CREATE TABLE IF NOT EXISTS request_logs (
    log_id           BIGSERIAL PRIMARY KEY,
    user_id          BIGINT REFERENCES users(user_id) ON UPDATE CASCADE ON DELETE SET NULL,
    service_id       BIGINT REFERENCES api_services(service_id) ON UPDATE CASCADE ON DELETE SET NULL,
    status_code      INT NOT NULL,
    response_time_ms DOUBLE PRECISION NOT NULL,
    created_at       TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_request_logs_user_created ON request_logs(user_id, created_at DESC);

-- ============================================================
-- Seed Data (Idempotent via ON CONFLICT)
-- ============================================================

-- Plans
INSERT INTO subscription_plans (plan_id, plan_name, request_limit, window_seconds)
VALUES
    (1, 'Free',    5,   60),
    (2, 'Premium', 20,  60),
    (3, 'Admin',   100, 60)
ON CONFLICT (plan_id) DO UPDATE
SET plan_name      = EXCLUDED.plan_name,
    request_limit  = EXCLUDED.request_limit,
    window_seconds = EXCLUDED.window_seconds;

-- Users
INSERT INTO users (user_id, username, email, plan_id)
VALUES
    (101, 'Arun',      'arun@example.com',  1),
    (102, 'Priya',     'priya@example.com', 2),
    (103, 'Ravi',      'ravi@example.com',  1),
    (104, 'AdminUser', 'admin@example.com', 3)
ON CONFLICT (user_id) DO UPDATE
SET username = EXCLUDED.username,
    email    = EXCLUDED.email,
    plan_id  = EXCLUDED.plan_id;

-- Backend Services
INSERT INTO api_services (service_id, service_name, base_url, is_active)
VALUES
    (1, 'user',    'http://user-service:8001',    TRUE),
    (2, 'product', 'http://product-service:8002', TRUE),
    (3, 'order',   'http://order-service:8003',   TRUE),
    (4, 'payment', 'http://payment-service:8004', TRUE)
ON CONFLICT (service_id) DO UPDATE
SET service_name = EXCLUDED.service_name,
    base_url     = EXCLUDED.base_url,
    is_active    = EXCLUDED.is_active;

-- Rate Limit Policies (payment limits are stricter across all plans)
INSERT INTO rate_limit_policies (plan_id, service_id, algorithm, request_limit, window_seconds, is_active)
VALUES
    -- Free plan (plan_id = 1)
    (1, 1, 'token_bucket',   5,  60, TRUE),  -- user
    (1, 2, 'token_bucket',   5,  60, TRUE),  -- product
    (1, 3, 'sliding_window', 5,  60, TRUE),  -- order
    (1, 4, 'sliding_window', 2,  60, TRUE),  -- payment (stricter)

    -- Premium plan (plan_id = 2)
    (2, 1, 'token_bucket',   20, 60, TRUE),  -- user
    (2, 2, 'token_bucket',   20, 60, TRUE),  -- product
    (2, 3, 'sliding_window', 20, 60, TRUE),  -- order
    (2, 4, 'sliding_window', 10, 60, TRUE),  -- payment (stricter)

    -- Admin plan (plan_id = 3)
    (3, 1, 'token_bucket',   100, 60, TRUE), -- user
    (3, 2, 'token_bucket',   100, 60, TRUE), -- product
    (3, 3, 'sliding_window', 100, 60, TRUE), -- order
    (3, 4, 'sliding_window', 30,  60, TRUE)  -- payment (stricter)
ON CONFLICT (plan_id, service_id) DO UPDATE
SET algorithm      = EXCLUDED.algorithm,
    request_limit  = EXCLUDED.request_limit,
    window_seconds = EXCLUDED.window_seconds,
    is_active      = EXCLUDED.is_active;

-- Sync sequences with seeded IDs
SELECT setval('subscription_plans_plan_id_seq', (SELECT COALESCE(MAX(plan_id), 1) FROM subscription_plans));
SELECT setval('users_user_id_seq',              (SELECT COALESCE(MAX(user_id), 1)  FROM users));
SELECT setval('api_services_service_id_seq',    (SELECT COALESCE(MAX(service_id), 1) FROM api_services));
SELECT setval('rate_limit_policies_policy_id_seq', (SELECT COALESCE(MAX(policy_id), 1) FROM rate_limit_policies));
