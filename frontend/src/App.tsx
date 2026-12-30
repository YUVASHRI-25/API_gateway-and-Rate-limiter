import { useCallback, useEffect, useState } from "react";

interface UserInfo {
  user_id: number;
  username: string;
  plan_id: number;
  plan_name: string;
}

interface HealthState {
  status: string;
  instance_id: string;
  postgres: string;
  redis: string;
}

interface RequestLog {
  id: string;
  endpoint: string;
  status: number;
  limit: string | null;
  remaining: string | null;
  retryAfter: string | null;
  instance: string | null;
  detail: string;
}

interface Policy {
  policy_id: number;
  plan_id: number;
  plan_name: string;
  service_id: number;
  service_name: string;
  algorithm: "token_bucket" | "sliding_window";
  request_limit: number;
  window_seconds: number;
  is_active: boolean;
}

interface MetricsData {
  instance_id: string;
  live: {
    total_requests: number;
    avg_response_time_ms: number;
    rate_limited_count: number;
    abuse_blocked_count: number;
    queued_logs: number;
  };
  historical: {
    total_requests: number;
    avg_response_time_ms: number;
    rate_limited_429_count: number;
    by_service: Array<{
      service_name: string;
      requests: number;
      avg_response_time_ms: number;
      blocked_429: number;
    }>;
  };
}

const TEST_ACCOUNTS = [
  { user_id: 101, label: "Arun (Free)" },
  { user_id: 102, label: "Priya (Premium)" },
  { user_id: 104, label: "AdminUser (Admin)" },
];

const SERVICES = [
  { label: "GET /api/users", method: "GET", path: "/api/users" },
  { label: "GET /api/products", method: "GET", path: "/api/products" },
  { label: "GET /api/orders", method: "GET", path: "/api/orders" },
  { label: "POST /api/payments", method: "POST", path: "/api/payments" },
];

export default function App() {
  // Keep JWT in memory only (never localStorage)
  const [token, setToken] = useState<string | null>(null);
  const [activeUser, setActiveUser] = useState<UserInfo | null>(null);
  const [health, setHealth] = useState<HealthState | null>(null);
  const [selectedService, setSelectedService] = useState(SERVICES[1].path);
  const [logs, setLogs] = useState<RequestLog[]>([]);
  const [policies, setPolicies] = useState<Policy[]>([]);
  const [metrics, setMetrics] = useState<MetricsData | null>(null);
  const [loadingAuth, setLoadingAuth] = useState(false);
  const [loadingTest, setLoadingTest] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const fetchHealth = useCallback(async () => {
    try {
      const res = await fetch("/health");
      if (res.ok) {
        setHealth(await res.json());
      }
    } catch {
      setHealth(null);
    }
  }, []);

  const fetchAdminData = useCallback(async (jwtToken: string) => {
    try {
      const headers = { Authorization: `Bearer ${jwtToken}` };
      const [polRes, metRes] = await Promise.all([
        fetch("/admin/rate-limits", { headers }),
        fetch("/admin/metrics", { headers }),
      ]);
      if (polRes.ok) {
        const data = await polRes.json();
        setPolicies(data.policies ?? []);
      }
      if (metRes.ok) {
        setMetrics(await metRes.json());
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to load admin data");
    }
  }, []);

  useEffect(() => {
    fetchHealth();
    const id = setInterval(fetchHealth, 10000);
    return () => clearInterval(id);
  }, [fetchHealth]);

  const switchAccount = async (userId: number) => {
    setLoadingAuth(true);
    setErrorMsg(null);
    try {
      const res = await fetch("/auth/token", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ user_id: userId }),
      });
      if (!res.ok) {
        throw new Error(`Token request failed (${res.status})`);
      }
      const data = await res.json();
      setToken(data.access_token);
      setActiveUser(data.user);
      if (data.user.plan_name.toLowerCase() === "admin") {
        await fetchAdminData(data.access_token);
      } else {
        setPolicies([]);
        setMetrics(null);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Authentication error");
    } finally {
      setLoadingAuth(false);
    }
  };

  const sendSingleRequest = async (): Promise<void> => {
    if (!token) {
      setErrorMsg("Select a test account first to issue a dev JWT.");
      return;
    }
    const svc = SERVICES.find((s) => s.path === selectedService) ?? SERVICES[0];
    const options: RequestInit = {
      method: svc.method,
      headers: {
        Authorization: `Bearer ${token}`,
        "Content-Type": "application/json",
      },
    };
    if (svc.method === "POST") {
      options.body = JSON.stringify({ order_id: 5001, amount: 49.99, currency: "USD" });
    }

    const res = await fetch(svc.path, options);
    let detail = "";
    try {
      const json = await res.json();
      detail = json.message ?? json.detail ?? "OK";
    } catch {
      detail = res.statusText;
    }

    const entry: RequestLog = {
      id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      endpoint: `${svc.method} ${svc.path}`,
      status: res.status,
      limit: res.headers.get("X-RateLimit-Limit"),
      remaining: res.headers.get("X-RateLimit-Remaining"),
      retryAfter: res.headers.get("Retry-After"),
      instance: res.headers.get("X-Gateway-Instance"),
      detail,
    };
    setLogs((prev) => [entry, ...prev].slice(0, 40));
  };

  const runTest = async (count: number) => {
    setLoadingTest(true);
    setErrorMsg(null);
    try {
      for (let i = 0; i < count; i++) {
        await sendSingleRequest();
      }
      if (token && activeUser?.plan_name.toLowerCase() === "admin") {
        await fetchAdminData(token);
      }
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Request failed");
    } finally {
      setLoadingTest(false);
    }
  };

  const updatePolicy = async (policy: Policy, patch: Partial<Policy>) => {
    if (!token) return;
    setErrorMsg(null);
    try {
      const res = await fetch(`/admin/rate-limits/${policy.policy_id}`, {
        method: "PUT",
        headers: {
          Authorization: `Bearer ${token}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify(patch),
      });
      if (!res.ok) {
        throw new Error(`Policy update failed (${res.status})`);
      }
      await fetchAdminData(token);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Failed to update policy");
    }
  };

  return (
    <div className="container">
      <header>
        <div>
          <h1>API Gateway & Rate Limiter</h1>
          <div className="muted">Dev & System Design Control Panel</div>
        </div>
        <div className="row">
          {health ? (
            <>
              <span className={`badge ${health.status === "healthy" ? "ok" : "warn"}`}>
                Gateway: {health.status} ({health.instance_id})
              </span>
              <span className={`badge ${health.postgres === "up" ? "ok" : "err"}`}>
                PG: {health.postgres}
              </span>
              <span className={`badge ${health.redis === "up" ? "ok" : "err"}`}>
                Redis: {health.redis}
              </span>
            </>
          ) : (
            <span className="badge err">Gateway unreachable</span>
          )}
        </div>
      </header>

      {errorMsg && (
        <div className="card" style={{ borderColor: "var(--err)", marginBottom: 16 }}>
          <span className="badge err">Error</span> {errorMsg}
        </div>
      )}

      <div className="grid">
        <div className="card">
          <h2>1. User & Token Switcher (Dev Only)</h2>
          <p className="muted">
            JWT is stored in React memory only. Switch accounts to test plan limits.
          </p>
          <div className="row" style={{ marginBottom: 12 }}>
            {TEST_ACCOUNTS.map((acc) => (
              <button
                key={acc.user_id}
                onClick={() => switchAccount(acc.user_id)}
                disabled={loadingAuth}
                className={activeUser?.user_id === acc.user_id ? "" : "secondary"}
              >
                {acc.label}
              </button>
            ))}
          </div>
          {activeUser ? (
            <div className="muted">
              Active: <strong>{activeUser.username}</strong> (ID {activeUser.user_id}, Plan:{" "}
              <span className="badge ok">{activeUser.plan_name}</span>)
            </div>
          ) : (
            <div className="muted">No active token issued yet.</div>
          )}
        </div>

        <div className="card">
          <h2>2. Live API & Burst Tester</h2>
          <div className="row" style={{ marginBottom: 10 }}>
            <select
              value={selectedService}
              onChange={(e) => setSelectedService(e.target.value)}
            >
              {SERVICES.map((s) => (
                <option key={s.path} value={s.path}>
                  {s.label}
                </option>
              ))}
            </select>
            <button onClick={() => runTest(1)} disabled={loadingTest || !token}>
              Send 1
            </button>
            <button
              className="secondary"
              onClick={() => runTest(6)}
              disabled={loadingTest || !token}
            >
              Burst 6
            </button>
            <button className="secondary" onClick={() => setLogs([])}>
              Clear
            </button>
          </div>

          <div className="log-list">
            {logs.length === 0 ? (
              <div className="muted">No requests sent yet.</div>
            ) : (
              logs.map((log) => (
                <div
                  key={log.id}
                  className={`log-item ${log.status === 429 ? "rate-limited" : ""}`}
                >
                  <div>
                    <span
                      className={`badge ${
                        log.status < 400 ? "ok" : log.status === 429 ? "err" : "warn"
                      }`}
                    >
                      {log.status}
                    </span>{" "}
                    <strong>{log.endpoint}</strong>{" "}
                    <span className="muted">({log.detail})</span>
                  </div>
                  <div className="muted">
                    {log.instance ?? "-"} | Rem: {log.remaining ?? "-"}/{log.limit ?? "-"}
                    {log.retryAfter ? ` | Retry: ${log.retryAfter}s` : ""}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>

      {activeUser?.plan_name.toLowerCase() === "admin" ? (
        <div className="grid">
          <div className="card">
            <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
              <h2 style={{ margin: 0 }}>3. Rate Limit Policies (Admin)</h2>
              <button className="secondary" onClick={() => token && fetchAdminData(token)}>
                Refresh
              </button>
            </div>
            <table>
              <thead>
                <tr>
                  <th>Plan</th>
                  <th>Service</th>
                  <th>Algorithm</th>
                  <th>Limit</th>
                  <th>Window(s)</th>
                </tr>
              </thead>
              <tbody>
                {policies.map((p) => (
                  <tr key={p.policy_id}>
                    <td>{p.plan_name}</td>
                    <td>{p.service_name}</td>
                    <td>
                      <select
                        value={p.algorithm}
                        onChange={(e) =>
                          updatePolicy(p, {
                            algorithm: e.target.value as Policy["algorithm"],
                          })
                        }
                      >
                        <option value="token_bucket">token_bucket</option>
                        <option value="sliding_window">sliding_window</option>
                      </select>
                    </td>
                    <td>
                      <input
                        type="number"
                        min={1}
                        defaultValue={p.request_limit}
                        style={{ width: 70 }}
                        onBlur={(e) => {
                          const val = Number(e.target.value);
                          if (val > 0 && val !== p.request_limit) {
                            updatePolicy(p, { request_limit: val });
                          }
                        }}
                      />
                    </td>
                    <td>{p.window_seconds}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="card">
            <h2>4. Gateway Metrics</h2>
            {metrics ? (
              <>
                <div className="row" style={{ marginBottom: 12 }}>
                  <span className="badge ok">
                    Live ({metrics.instance_id}): {metrics.live.total_requests} reqs
                  </span>
                  <span className="badge warn">
                    429s: {metrics.live.rate_limited_count} | Blocked:{" "}
                    {metrics.live.abuse_blocked_count}
                  </span>
                  <span className="badge ok">
                    Historical: {metrics.historical.total_requests} reqs (avg{" "}
                    {metrics.historical.avg_response_time_ms} ms)
                  </span>
                </div>
                <table>
                  <thead>
                    <tr>
                      <th>Service</th>
                      <th>Requests</th>
                      <th>Avg (ms)</th>
                      <th>429s</th>
                    </tr>
                  </thead>
                  <tbody>
                    {metrics.historical.by_service.map((s) => (
                      <tr key={s.service_name}>
                        <td>{s.service_name}</td>
                        <td>{s.requests}</td>
                        <td>{s.avg_response_time_ms}</td>
                        <td>{s.blocked_429}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </>
            ) : (
              <div className="muted">Loading metrics...</div>
            )}
          </div>
        </div>
      ) : (
        <div className="card muted">
          Switch to <strong>AdminUser (Admin)</strong> to view and edit rate-limit policies and
          gateway metrics.
        </div>
      )}
    </div>
  );
}
