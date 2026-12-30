import os

from locust import HttpUser, between, task


class BaseGatewayUser(HttpUser):
    abstract = True
    host = os.getenv("LOCUST_HOST", "http://localhost:8000")
    wait_time = between(0.5, 1.5)
    test_user_id: int = 101
    token: str = ""

    def on_start(self) -> None:
        resp = self.client.post(
            "/auth/token",
            json={"user_id": self.test_user_id},
            name="/auth/token",
        )
        if resp.status_code == 200:
            self.token = resp.json()["access_token"]

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"} if self.token else {}

    @task(4)
    def get_products(self) -> None:
        with self.client.get(
            "/api/products",
            headers=self._headers(),
            name="/api/products",
            catch_response=True,
        ) as resp:
            if resp.status_code in (200, 429):
                resp.success()
            else:
                resp.failure(f"Unexpected status {resp.status_code}")

    @task(2)
    def get_orders(self) -> None:
        with self.client.get(
            "/api/orders",
            headers=self._headers(),
            name="/api/orders",
            catch_response=True,
        ) as resp:
            if resp.status_code in (200, 429):
                resp.success()
            else:
                resp.failure(f"Unexpected status {resp.status_code}")

    @task(1)
    def create_payment(self) -> None:
        with self.client.post(
            "/api/payments",
            json={"order_id": 5001, "amount": 49.99, "currency": "USD"},
            headers=self._headers(),
            name="/api/payments",
            catch_response=True,
        ) as resp:
            if resp.status_code in (201, 429):
                resp.success()
            else:
                resp.failure(f"Unexpected status {resp.status_code}")


class FreePlanUser(BaseGatewayUser):
    weight = 5
    test_user_id = 101


class PremiumPlanUser(BaseGatewayUser):
    weight = 3
    test_user_id = 102


class AdminPlanUser(BaseGatewayUser):
    weight = 1
    test_user_id = 104
