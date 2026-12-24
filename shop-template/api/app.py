import os
import uuid

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from catalog import PRODUCTS

app = FastAPI(title="shop-api")
app.add_middleware(
    CORSMiddleware,
    allow_origins=os.environ.get("SHOP_WEB_ORIGIN", "http://127.0.0.1:9101").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)

SHIPPING_FLAT = 4.99
FREE_SHIPPING_OVER = 50.0


class LineItem(BaseModel):
    product_id: str
    qty: int = 1


class CheckoutRequest(BaseModel):
    items: list[LineItem]


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/products")
def products():
    return {"products": PRODUCTS}


@app.post("/checkout")
def checkout(req: CheckoutRequest):
    if not req.items:
        raise HTTPException(status_code=400, detail="cart is empty")
    by_id = {p["id"]: p for p in PRODUCTS}
    subtotal = 0.0
    for item in req.items:
        product = by_id.get(item.product_id)
        if product is None:
            raise HTTPException(status_code=404, detail=f"unknown product {item.product_id}")
        subtotal += product["price"] * item.qty
    shipping = 0.0 if subtotal >= FREE_SHIPPING_OVER else SHIPPING_FLAT
    total = subtotal + shipping
    print(f"checkout ok lines={len(req.items)} total={total:.2f}", flush=True)
    return {
        "order_id": "ord_" + uuid.uuid4().hex[:10],
        "line_count": len(req.items),
        "subtotal": round(subtotal, 2),
        "shipping": round(shipping, 2),
        "total": round(total, 2),
        "currency": "USD",
    }
