from fastapi import FastAPI, Header, HTTPException

app = FastAPI(title="User Service", version="1.0.0")

MOCK_USERS = {
    101: {"user_id": 101, "username": "Arun", "email": "arun@example.com", "plan": "Free"},
    102: {"user_id": 102, "username": "Priya", "email": "priya@example.com", "plan": "Premium"},
    103: {"user_id": 103, "username": "Ravi", "email": "ravi@example.com", "plan": "Free"},
    104: {"user_id": 104, "username": "AdminUser", "email": "admin@example.com", "plan": "Admin"},
}


@app.get("/health")
def health():
    return {"status": "ok", "service": "user-service"}


@app.get("/users")
def list_users(
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
    x_request_id: str | None = Header(default=None, alias="X-Request-ID"),
):
    return {
        "service": "user-service",
        "requested_by": x_user_id,
        "request_id": x_request_id,
        "users": list(MOCK_USERS.values()),
    }


@app.get("/users/{user_id}")
def get_user(
    user_id: int,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
    x_request_id: str | None = Header(default=None, alias="X-Request-ID"),
):
    user = MOCK_USERS.get(user_id)
    if not user:
        raise HTTPException(status_code=404, detail=f"User {user_id} not found")
    return {
        "service": "user-service",
        "requested_by": x_user_id,
        "request_id": x_request_id,
        "user": user,
    }
