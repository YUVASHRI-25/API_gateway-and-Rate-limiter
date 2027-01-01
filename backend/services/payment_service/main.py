from datetime import datetime, timezone
from fastapi import FastAPI, Header, HTTPException, status
from pydantic import BaseModel

app = FastAPI(title="Payment Service", version="1.0.0")

MOCK_PAYMENTS = {
    9001: {"payment_id": 9001, "order_id": 5001, "amount": 129.99, "currency": "USD", "status": "completed"},
}


class PaymentCreate(BaseModel):
    order_id: int
    amount: float
    currency: str = "USD"


@app.get("/health")
def health():
    return {"status": "ok", "service": "payment-service"}


@app.post("/payments", status_code=status.HTTP_201_CREATED)
def create_payment(
    payload: PaymentCreate,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
    x_request_id: str | None = Header(default=None, alias="X-Request-ID"),
):
    payment_id = 9001 + len(MOCK_PAYMENTS)
    payment = {
        "payment_id": payment_id,
        "order_id": payload.order_id,
        "amount": payload.amount,
        "currency": payload.currency,
        "status": "completed",
        "user_id": int(x_user_id) if x_user_id and x_user_id.isdigit() else None,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    MOCK_PAYMENTS[payment_id] = payment
    return {
        "service": "payment-service",
        "requested_by": x_user_id,
        "request_id": x_request_id,
        "payment": payment,
    }


@app.get("/payments/{payment_id}")
def get_payment(
    payment_id: int,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
    x_request_id: str | None = Header(default=None, alias="X-Request-ID"),
):
    payment = MOCK_PAYMENTS.get(payment_id)
    if not payment:
        raise HTTPException(status_code=404, detail=f"Payment {payment_id} not found")
    return {
        "service": "payment-service",
        "requested_by": x_user_id,
        "request_id": x_request_id,
        "payment": payment,
    }
