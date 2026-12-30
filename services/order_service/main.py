from datetime import datetime, timezone
from fastapi import FastAPI, Header, status
from pydantic import BaseModel

app = FastAPI(title="Order Service", version="1.0.0")

MOCK_ORDERS = [
    {"order_id": 5001, "user_id": 101, "product_id": 1, "quantity": 1, "status": "confirmed"},
    {"order_id": 5002, "user_id": 102, "product_id": 2, "quantity": 2, "status": "shipped"},
]


class OrderCreate(BaseModel):
    product_id: int
    quantity: int = 1


@app.get("/health")
def health():
    return {"status": "ok", "service": "order-service"}


@app.get("/orders")
def list_orders(
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
    x_request_id: str | None = Header(default=None, alias="X-Request-ID"),
):
    return {
        "service": "order-service",
        "requested_by": x_user_id,
        "request_id": x_request_id,
        "orders": MOCK_ORDERS,
    }


@app.post("/orders", status_code=status.HTTP_201_CREATED)
def create_order(
    payload: OrderCreate,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
    x_request_id: str | None = Header(default=None, alias="X-Request-ID"),
):
    new_order = {
        "order_id": 5001 + len(MOCK_ORDERS),
        "user_id": int(x_user_id) if x_user_id and x_user_id.isdigit() else None,
        "product_id": payload.product_id,
        "quantity": payload.quantity,
        "status": "created",
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    MOCK_ORDERS.append(new_order)
    return {
        "service": "order-service",
        "requested_by": x_user_id,
        "request_id": x_request_id,
        "order": new_order,
    }
