from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_DB_PATH = "/tmp/goodcart.db" if os.getenv("VERCEL") else str(ROOT / "marketplace.db")
DB_PATH = Path(os.getenv("GOODCART_DATABASE_PATH", DEFAULT_DB_PATH))
SCHEMA = ROOT / "schema.sql"

app = FastAPI(title="GoodCart", docs_url=None, redoc_url=None)

TOKENS = {
    "demo-customer": ("customer", None),
    "demo-vendor": ("vendor", 1),
    "demo-vendor-2": ("vendor", 2),
    "demo-admin": ("admin", None),
}


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def initialize() -> None:
    with connect() as db:
        db.executescript(SCHEMA.read_text(encoding="utf-8"))
        if db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
            db.executemany("INSERT INTO users VALUES (?, ?, ?, ?)", [
                (1, "Maya Customer", "maya@example.test", "customer"),
                (2, "Green Basket", "green@example.test", "vendor"),
                (3, "Daily Pantry", "daily@example.test", "vendor"),
                (4, "Marketplace Admin", "admin@example.test", "admin"),
                (5, "New Harvest", "newharvest@example.test", "vendor"),
            ])
            db.executemany("INSERT INTO vendors (id, user_id, name, description, status) VALUES (?, ?, ?, ?, ?)", [
                (1, 2, "Green Basket", "Everyday essentials, picked fresh.", "approved"),
                (2, 3, "Daily Pantry", "Pantry staples from a neighborhood favorite.", "approved"),
                (3, 5, "New Harvest", "Seasonal produce and local pantry goods.", "pending"),
            ])
            db.executemany("INSERT INTO categories VALUES (?, ?)", [(1, "Dairy"), (2, "Essentials"), (3, "Grains"), (4, "Cooking"), (5, "Snacks")])
            db.executemany("INSERT INTO products VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)", [
                (1, 1, 1, "Amul Taaza Toned Milk", "Amul", "500 ml", 32.0, "🥛"),
                (2, 1, 2, "Tata Salt", "Tata", "1 kg", 26.0, "🧂"),
                (3, 2, 3, "Aashirvaad Atta", "Aashirvaad", "5 kg", 259.0, "🌾"),
                (4, 2, 4, "Fortune Sunflower Oil", "Fortune", "1 L", 145.0, "🫒"),
                (5, 1, 5, "Maggi Masala Noodles", "Maggi", "70 g", 14.0, "🍜"),
            ])
            db.executemany("INSERT INTO inventory (product_id, quantity) VALUES (?, ?)", [(1, 24), (2, 40), (3, 12), (4, 18), (5, 60)])
            db.executemany("INSERT INTO platforms (name, source_type) VALUES (?, 'mock')", [("Blinkit",), ("Zepto",), ("Instamart",)])
            platform_ids = {row["name"]: row["id"] for row in db.execute("SELECT id, name FROM platforms")}
            quotes = {
                1: [("Blinkit", 34, 36, 1), ("Zepto", 32, 35, 1), ("Instamart", 33, 33, 1)],
                2: [("Blinkit", 28, 30, 1), ("Zepto", 26, 28, 1), ("Instamart", 27, 27, 1)],
                3: [("Blinkit", 265, 290, 1), ("Zepto", 259, 280, 1), ("Instamart", 269, 285, 0)],
                4: [("Blinkit", 145, 159, 1), ("Zepto", 149, 159, 1), ("Instamart", 147, 155, 1)],
                5: [("Blinkit", 14, 15, 1), ("Zepto", 15, 15, 1), ("Instamart", 14, 14, 0)],
            }
            for product_id, entries in quotes.items():
                for name, price, list_price, available in entries:
                    db.execute("INSERT INTO product_prices (product_id, platform_id, price, list_price, available) VALUES (?, ?, ?, ?, ?)", (product_id, platform_ids[name], price, list_price, available))


initialize()


def identity(authorization: str | None) -> tuple[str, int | None] | None:
    if not authorization:
        return None
    token = authorization.removeprefix("Bearer ").strip()
    return TOKENS.get(token)


def require_role(authorization: str | None, *roles: str) -> tuple[str, int | None]:
    current = identity(authorization)
    if current is None:
        raise HTTPException(401, "Sign-in required.")
    if current[0] not in roles:
        raise HTTPException(403, "You do not have permission for this action.")
    return current


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"ok": True, "database": "sqlite", "mode": "demo", "platform": "vercel"}


@app.get("/api/state")
def state() -> dict[str, Any]:
    with connect() as db:
        products = [dict(row) for row in db.execute("""SELECT p.*, c.name AS category, v.name AS vendor,
            i.quantity, (i.quantity > 0) AS available FROM products p
            JOIN categories c ON c.id=p.category_id JOIN vendors v ON v.id=p.vendor_id
            JOIN inventory i ON i.product_id=p.id WHERE p.active=1 ORDER BY p.id""")]
        prices = [dict(row) for row in db.execute("""SELECT pp.*, pl.name AS platform FROM product_prices pp
            JOIN platforms pl ON pl.id=pp.platform_id ORDER BY pp.product_id, pp.price""")]
        vendors = [dict(row) for row in db.execute("SELECT * FROM vendors ORDER BY id")]
        categories = [dict(row) for row in db.execute("SELECT * FROM categories ORDER BY name")]
        platforms = [dict(row) for row in db.execute("SELECT * FROM platforms ORDER BY name")]
        orders = [dict(row) for row in db.execute("""SELECT o.*, v.name AS vendor,
            (SELECT GROUP_CONCAT(p.name || ' x' || oi.quantity, ', ') FROM order_items oi
             JOIN products p ON p.id=oi.product_id WHERE oi.order_id=o.id) AS items
            FROM orders o JOIN vendors v ON v.id=o.vendor_id ORDER BY o.id DESC""")]
    return {"products": products, "prices": prices, "vendors": vendors, "orders": orders, "categories": categories, "platforms": platforms}


@app.post("/api/orders")
def create_orders(payload: dict[str, Any], authorization: str | None = Header(default=None)) -> dict[str, Any]:
    require_role(authorization, "customer")
    items = payload.get("items")
    if not isinstance(items, list) or not items:
        raise HTTPException(400, "Add at least one item before checkout.")

    grouped: dict[int, list[tuple[int, int, float]]] = {}
    with connect() as db:
        for item in items:
            try:
                product_id = int(item["product_id"])
                quantity = int(item["quantity"])
            except (KeyError, TypeError, ValueError):
                raise HTTPException(400, "Each item needs a product_id and quantity.")
            if quantity < 1 or quantity > 50:
                raise HTTPException(400, "Quantity must be between 1 and 50.")
            product = db.execute("""SELECT p.id, p.vendor_id, p.price, i.quantity FROM products p
                JOIN inventory i ON i.product_id=p.id WHERE p.id=? AND p.active=1""", (product_id,)).fetchone()
            if product is None or product["quantity"] < quantity:
                raise HTTPException(409, "An item is unavailable or has insufficient stock.")
            grouped.setdefault(product["vendor_id"], []).append((product_id, quantity, product["price"]))

        created = []
        try:
            for vendor_id, vendor_items in grouped.items():
                subtotal = sum(quantity * price for _, quantity, price in vendor_items)
                cursor = db.execute("INSERT INTO orders (customer_id, vendor_id, subtotal) VALUES (1, ?, ?)", (vendor_id, subtotal))
                order_id = cursor.lastrowid
                for product_id, quantity, price in vendor_items:
                    db.execute("INSERT INTO order_items (order_id, product_id, quantity, unit_price) VALUES (?, ?, ?, ?)", (order_id, product_id, quantity, price))
                    db.execute("UPDATE inventory SET quantity=quantity-?, updated_at=CURRENT_TIMESTAMP WHERE product_id=?", (quantity, product_id))
                db.execute("INSERT INTO payments (order_id, amount, status) VALUES (?, ?, 'demo_paid')", (order_id, subtotal))
                db.execute("INSERT INTO commissions (order_id, vendor_id, rate, amount) VALUES (?, ?, 0.10, ?)", (order_id, vendor_id, round(subtotal * 0.10, 2)))
                created.append({"id": order_id, "vendor_id": vendor_id, "subtotal": subtotal, "status": "placed"})
            db.commit()
        except sqlite3.Error:
            db.rollback()
            raise
    return {"orders": created, "message": "Demo checkout complete. Orders were split by vendor."}


@app.post("/api/payments/payment-intent")
def payment_intent(payload: dict[str, Any], authorization: str | None = Header(default=None)) -> dict[str, Any]:
    require_role(authorization, "customer")
    try:
        amount = int(payload["amount_paise"])
        idempotency_key = str(payload.get("idempotency_key", "")).strip() or None
        from payments import create_payment_intent

        intent = create_payment_intent(amount, idempotency_key=idempotency_key)
        return {"id": intent["id"], "client_secret": intent["client_secret"], "status": intent["status"]}
    except KeyError:
        raise HTTPException(400, "amount_paise is required")
    except (TypeError, ValueError) as error:
        raise HTTPException(400, str(error))
    except RuntimeError as error:
        raise HTTPException(503, str(error))


@app.get("/")
def index() -> FileResponse:
    return FileResponse(ROOT / "index.html")


@app.get("/{path:path}", include_in_schema=False)
def serve_frontend(path: str) -> FileResponse:
    return FileResponse(ROOT / "index.html")
