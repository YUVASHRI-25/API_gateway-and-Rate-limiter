from fastapi import FastAPI, Header, HTTPException

app = FastAPI(title="Product Service", version="1.0.0")

MOCK_PRODUCTS = {
    1: {"product_id": 1, "name": "Mechanical Keyboard", "price": 129.99, "stock": 42},
    2: {"product_id": 2, "name": "27-inch 4K Monitor", "price": 399.00, "stock": 15},
    3: {"product_id": 3, "name": "USB-C Hub", "price": 49.50, "stock": 110},
}


@app.get("/health")
def health():
    return {"status": "ok", "service": "product-service"}


@app.get("/products")
def list_products(
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
    x_request_id: str | None = Header(default=None, alias="X-Request-ID"),
):
    return {
        "service": "product-service",
        "requested_by": x_user_id,
        "request_id": x_request_id,
        "products": list(MOCK_PRODUCTS.values()),
    }


@app.get("/products/{product_id}")
def get_product(
    product_id: int,
    x_user_id: str | None = Header(default=None, alias="X-User-ID"),
    x_request_id: str | None = Header(default=None, alias="X-Request-ID"),
):
    product = MOCK_PRODUCTS.get(product_id)
    if not product:
        raise HTTPException(status_code=404, detail=f"Product {product_id} not found")
    return {
        "service": "product-service",
        "requested_by": x_user_id,
        "request_id": x_request_id,
        "product": product,
    }
