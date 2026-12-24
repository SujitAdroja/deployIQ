from fastapi.testclient import TestClient

from app import app

client = TestClient(app)


def test_health():
    assert client.get("/health").json() == {"status": "ok"}


def test_products_listed():
    products = client.get("/products").json()["products"]
    assert len(products) >= 3


def test_checkout_total_includes_shipping():
    res = client.post("/checkout", json={"items": [{"product_id": "mug", "qty": 1}]})
    assert res.status_code == 200
    body = res.json()
    assert body["total"] == 18.99
    assert body["line_count"] == 1


def test_empty_cart_rejected():
    assert client.post("/checkout", json={"items": []}).status_code == 400
