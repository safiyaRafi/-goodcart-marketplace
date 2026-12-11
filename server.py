from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "marketplace.db"
SCHEMA = ROOT / "schema.sql"
TOKENS = {
    "demo-customer": ("customer", None),
    "demo-vendor": ("vendor", 1),
    "demo-vendor-2": ("vendor", 2),
    "demo-admin": ("admin", None),
}
COMMISSION_RATE = 0.10

SEED_PRODUCTS = [
    (1, 1, 1, "Amul Taaza Toned Milk", "Amul", "500 ml", 32.00, "🥛", 24),
    (2, 1, 2, "Tata Salt", "Tata", "1 kg", 26.00, "🧂", 40),
    (3, 2, 3, "Aashirvaad Atta", "Aashirvaad", "5 kg", 259.00, "🌾", 12),
    (4, 2, 4, "Fortune Sunflower Oil", "Fortune", "1 L", 145.00, "🫒", 18),
    (5, 1, 5, "Maggi Masala Noodles", "Maggi", "70 g", 14.00, "🍜", 60),
]
COMPARISONS = {
    1: [("Blinkit", 34, 36, 1), ("Zepto", 32, 35, 1), ("Instamart", 33, 33, 1)],
    2: [("Blinkit", 28, 30, 1), ("Zepto", 26, 28, 1), ("Instamart", 27, 27, 1)],
    3: [("Blinkit", 265, 290, 1), ("Zepto", 259, 280, 1), ("Instamart", 269, 285, 0)],
    4: [("Blinkit", 145, 159, 1), ("Zepto", 149, 159, 1), ("Instamart", 147, 155, 1)],
    5: [("Blinkit", 14, 15, 1), ("Zepto", 15, 15, 1), ("Instamart", 14, 14, 0)],
}


def connect() -> sqlite3.Connection:
    db = sqlite3.connect(DB_PATH)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    return db


def initialize() -> None:
    with connect() as db:
        db.executescript(SCHEMA.read_text(encoding="utf-8"))
        if db.execute("SELECT COUNT(*) FROM users").fetchone()[0]:
            if db.execute("SELECT COUNT(*) FROM vendors WHERE id=3").fetchone()[0] == 0:
                db.execute("INSERT OR IGNORE INTO users (id, name, email, role) VALUES (5, 'New Harvest', 'newharvest@example.test', 'vendor')")
                db.execute("INSERT INTO vendors (id, user_id, name, description, status) VALUES (3, 5, 'New Harvest', 'Seasonal produce and local pantry goods.', 'pending')")
            return
        db.executemany("INSERT INTO users VALUES (?, ?, ?, ?)", [
            (1, "Maya Customer", "maya@example.test", "customer"),
            (2, "Green Basket", "green@example.test", "vendor"),
            (3, "Daily Pantry", "daily@example.test", "vendor"),
            (4, "Marketplace Admin", "admin@example.test", "admin"),
            (5, "New Harvest", "newharvest@example.test", "vendor"),
        ])
        db.executemany("INSERT INTO vendors (id, user_id, name, description, status) VALUES (?, ?, ?, ?, 'approved')", [
            (1, 2, "Green Basket", "Everyday essentials, picked fresh."),
            (2, 3, "Daily Pantry", "Pantry staples from a neighborhood favorite."),
        ])
        db.execute("INSERT INTO vendors (id, user_id, name, description, status) VALUES (3, 5, 'New Harvest', 'Seasonal produce and local pantry goods.', 'pending')")
        db.executemany("INSERT INTO categories VALUES (?, ?)", [(i, name) for i, name in enumerate(["Dairy", "Essentials", "Grains", "Cooking", "Snacks"], 1)])
        db.executemany("INSERT INTO products VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)", [p[:8] for p in SEED_PRODUCTS])
        db.executemany("INSERT INTO inventory (product_id, quantity) VALUES (?, ?)", [(p[0], p[8]) for p in SEED_PRODUCTS])
        platform_names = sorted({entry[0] for entries in COMPARISONS.values() for entry in entries})
        db.executemany("INSERT INTO platforms (name, source_type) VALUES (?, 'mock')", [(name,) for name in platform_names])
        platform_ids = {row["name"]: row["id"] for row in db.execute("SELECT id, name FROM platforms")}
        now = datetime.now(timezone.utc).isoformat(timespec="minutes")
        for product_id, entries in COMPARISONS.items():
            for name, price, list_price, available in entries:
                db.execute("INSERT INTO product_prices (product_id, platform_id, price, list_price, available, last_updated) VALUES (?, ?, ?, ?, ?, ?)",
                           (product_id, platform_ids[name], price, list_price, available, now))


def row_dicts(rows: list[sqlite3.Row]) -> list[dict]:
    return [dict(row) for row in rows]


class Handler(BaseHTTPRequestHandler):
    server_version = "MarketDay/1.0"

    def log_message(self, _format: str, *_args: object) -> None:
        pass

    def send_json(self, payload: object, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def body_json(self) -> dict:
        length = min(int(self.headers.get("Content-Length", "0")), 1_000_000)
        return json.loads(self.rfile.read(length) or b"{}")

    def role(self) -> str | None:
        token = self.headers.get("Authorization", "").removeprefix("Bearer ")
        identity = TOKENS.get(token)
        return identity[0] if identity else None

    def vendor_id(self) -> int | None:
        token = self.headers.get("Authorization", "").removeprefix("Bearer ")
        identity = TOKENS.get(token)
        return identity[1] if identity else None

    def require_role(self, *roles: str) -> bool:
        role = self.role()
        if role not in roles:
            self.send_json({"error": "Sign-in required for this demo role."}, 401 if role is None else 403)
            return False
        return True

    def do_GET(self) -> None:
        path = urlparse(self.path).path
        if path == "/api/health":
            return self.send_json({"ok": True, "database": "sqlite", "mode": "demo"})
        if path == "/api/state":
            with connect() as db:
                products = row_dicts(db.execute("""SELECT p.*, c.name AS category, v.name AS vendor,
                    i.quantity, (i.quantity > 0) AS available FROM products p
                    JOIN categories c ON c.id=p.category_id JOIN vendors v ON v.id=p.vendor_id
                    JOIN inventory i ON i.product_id=p.id WHERE p.active=1 ORDER BY p.id""").fetchall())
                prices = row_dicts(db.execute("""SELECT pp.*, pl.name AS platform FROM product_prices pp
                    JOIN platforms pl ON pl.id=pp.platform_id ORDER BY pp.product_id, pp.price""").fetchall())
                vendors = row_dicts(db.execute("SELECT * FROM vendors ORDER BY id").fetchall())
                orders = row_dicts(db.execute("""SELECT o.*, v.name AS vendor,
                    (SELECT GROUP_CONCAT(p.name || ' x' || oi.quantity, ', ') FROM order_items oi JOIN products p ON p.id=oi.product_id WHERE oi.order_id=o.id) AS items
                    FROM orders o JOIN vendors v ON v.id=o.vendor_id ORDER BY o.id DESC""").fetchall())
                return self.send_json({"products": products, "prices": prices, "vendors": vendors, "orders": orders,
                    "categories": row_dicts(db.execute("SELECT * FROM categories ORDER BY name").fetchall()),
                    "platforms": row_dicts(db.execute("SELECT * FROM platforms ORDER BY name").fetchall())})
        return self.serve_static(path)

    def serve_static(self, path: str) -> None:
        relative = "index.html" if path in ("/", "") else path.lstrip("/")
        candidate = (ROOT / relative).resolve()
        if ROOT not in candidate.parents or not candidate.is_file():
            self.send_json({"error": "Not found"}, 404)
            return
        content_type = "text/html; charset=utf-8" if candidate.suffix == ".html" else "text/plain; charset=utf-8"
        body = candidate.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        try:
            data = self.body_json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            return self.send_json({"error": "Request body must be valid JSON."}, 400)
        if path == "/api/orders":
            if not self.require_role("customer"):
                return
            return self.create_orders(data)
        if path == "/api/products":
            if not self.require_role("vendor"):
                return
            return self.create_product(data)
        if path == "/api/vendors":
            if not self.require_role("customer"):
                return
            return self.register_vendor(data)
        if path == "/api/categories":
            if not self.require_role("admin"):
                return
            return self.create_category(data)
        self.send_json({"error": "Not found"}, 404)

    def register_vendor(self, data: dict) -> None:
        name = str(data.get("name", "")).strip()
        description = str(data.get("description", "")).strip()
        if not name or len(name) > 80 or len(description) > 240:
            return self.send_json({"error": "Shop name is required (80 characters max); description is limited to 240."}, 400)
        with connect() as db:
            vendor_id = db.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM vendors").fetchone()[0]
            user_id = db.execute("SELECT COALESCE(MAX(id), 0) + 1 FROM users").fetchone()[0]
            db.execute("INSERT INTO users (id, name, email, role) VALUES (?, ?, ?, 'vendor')",
                       (user_id, name, f"vendor{user_id}@example.test"))
            db.execute("INSERT INTO vendors (id, user_id, name, description, status) VALUES (?, ?, ?, ?, 'pending')",
                       (vendor_id, user_id, name, description))
            db.commit()
        self.send_json({"id": vendor_id, "status": "pending", "message": "Application submitted for admin review."}, 201)

    def create_category(self, data: dict) -> None:
        name = str(data.get("name", "")).strip()
        if not name or len(name) > 50:
            return self.send_json({"error": "Category name is required (50 characters max)."}, 400)
        try:
            with connect() as db:
                cursor = db.execute("INSERT INTO categories (name) VALUES (?)", (name,))
                db.commit()
        except sqlite3.IntegrityError:
            return self.send_json({"error": "That category already exists."}, 409)
        self.send_json({"id": cursor.lastrowid, "name": name}, 201)

    def create_orders(self, data: dict) -> None:
        items = data.get("items", [])
        if not isinstance(items, list) or not items:
            return self.send_json({"error": "Add at least one item before checkout."}, 400)
        grouped: dict[int, list[tuple[int, int, float]]] = {}
        with connect() as db:
            for item in items:
                try:
                    product_id, quantity = int(item["product_id"]), int(item["quantity"])
                except (KeyError, TypeError, ValueError):
                    return self.send_json({"error": "Each item needs a product_id and quantity."}, 400)
                if quantity < 1 or quantity > 50:
                    return self.send_json({"error": "Quantity must be between 1 and 50."}, 400)
                product = db.execute("""SELECT p.id, p.vendor_id, p.price, i.quantity FROM products p
                    JOIN inventory i ON i.product_id=p.id WHERE p.id=? AND p.active=1""", (product_id,)).fetchone()
                if product is None or product["quantity"] < quantity:
                    return self.send_json({"error": "An item is unavailable or has insufficient stock."}, 409)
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
                    db.execute("INSERT INTO commissions (order_id, vendor_id, rate, amount) VALUES (?, ?, ?, ?)", (order_id, vendor_id, COMMISSION_RATE, round(subtotal * COMMISSION_RATE, 2)))
                    created.append({"id": order_id, "vendor_id": vendor_id, "subtotal": subtotal, "commission": round(subtotal * COMMISSION_RATE, 2), "status": "placed"})
                db.commit()
            except sqlite3.Error:
                db.rollback()
                raise
        self.send_json({"orders": created, "message": "Demo checkout complete. Orders were split by vendor."}, 201)

    def create_product(self, data: dict) -> None:
        required = ("name", "brand", "size", "price", "category_id", "quantity")
        if any(key not in data for key in required):
            return self.send_json({"error": "Name, brand, size, price, category_id and quantity are required."}, 400)
        try:
            price, category_id, quantity = float(data["price"]), int(data["category_id"]), int(data["quantity"])
            if price < 0 or quantity < 0 or len(str(data["name"])) > 120:
                raise ValueError
        except (ValueError, TypeError):
            return self.send_json({"error": "Price, quantity or product name is invalid."}, 400)
        with connect() as db:
            user_id = 2 if self.vendor_id() == 1 else 3
            vendor = db.execute("SELECT id FROM vendors WHERE user_id=? AND status='approved'", (user_id,)).fetchone()
            if vendor is None or db.execute("SELECT id FROM categories WHERE id=?", (category_id,)).fetchone() is None:
                return self.send_json({"error": "Approved demo vendor and valid category required."}, 400)
            cursor = db.execute("INSERT INTO products (vendor_id, category_id, name, brand, size, price, image) VALUES (?, ?, ?, ?, ?, ?, ?)",
                                (vendor["id"], category_id, str(data["name"]).strip(), str(data["brand"]).strip(), str(data["size"]).strip(), price, str(data.get("image", "🛍️"))))
            db.execute("INSERT INTO inventory (product_id, quantity) VALUES (?, ?)", (cursor.lastrowid, quantity))
            db.commit()
            return self.send_json({"id": cursor.lastrowid, "message": "Product added."}, 201)

    def do_PATCH(self) -> None:
        path = urlparse(self.path).path.strip("/").split("/")
        try:
            data = self.body_json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            return self.send_json({"error": "Request body must be valid JSON."}, 400)
        if len(path) == 3 and path[:2] == ["api", "orders"]:
            if not self.require_role("vendor", "admin"):
                return
            return self.update_order(path[2], data)
        if len(path) == 3 and path[:2] == ["api", "vendors"]:
            if not self.require_role("admin"):
                return
            return self.update_vendor(path[2], data)
        if len(path) == 3 and path[:2] == ["api", "products"]:
            if not self.require_role("vendor", "admin"):
                return
            return self.update_product(path[2], data)
        self.send_json({"error": "Not found"}, 404)

    def update_order(self, order_id: str, data: dict) -> None:
        status = data.get("status")
        if status not in ("confirmed", "packing", "out_for_delivery", "delivered", "cancelled"):
            return self.send_json({"error": "Unsupported order status."}, 400)
        with connect() as db:
            order = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
            if order is None:
                return self.send_json({"error": "Order not found."}, 404)
            if self.role() == "vendor" and order["vendor_id"] != self.vendor_id():
                return self.send_json({"error": "This order belongs to another vendor."}, 403)
            db.execute("UPDATE orders SET status=? WHERE id=?", (status, order_id))
            db.commit()
        self.send_json({"id": int(order_id), "status": status})

    def update_vendor(self, vendor_id: str, data: dict) -> None:
        status = data.get("status")
        if status not in ("approved", "rejected"):
            return self.send_json({"error": "Status must be approved or rejected."}, 400)
        with connect() as db:
            cursor = db.execute("UPDATE vendors SET status=? WHERE id=?", (status, vendor_id))
            if cursor.rowcount == 0:
                return self.send_json({"error": "Vendor not found."}, 404)
            db.commit()
        self.send_json({"id": int(vendor_id), "status": status})

    def update_product(self, product_id: str, data: dict) -> None:
        allowed = {"price", "quantity", "name", "active"}
        changes = {key: data[key] for key in data if key in allowed}
        if not changes:
            return self.send_json({"error": "No editable product fields supplied."}, 400)
        try:
            with connect() as db:
                product = db.execute("SELECT vendor_id FROM products WHERE id=?", (product_id,)).fetchone()
                if product is None:
                    return self.send_json({"error": "Product not found."}, 404)
                if self.role() == "vendor" and product["vendor_id"] != self.vendor_id():
                    return self.send_json({"error": "This product belongs to another vendor."}, 403)
                if "price" in changes:
                    price = float(changes["price"])
                    if price < 0:
                        raise ValueError
                    db.execute("UPDATE products SET price=? WHERE id=?", (price, product_id))
                if "name" in changes:
                    db.execute("UPDATE products SET name=? WHERE id=?", (str(changes["name"])[:120], product_id))
                if "active" in changes:
                    db.execute("UPDATE products SET active=? WHERE id=?", (int(bool(changes["active"])), product_id))
                if "quantity" in changes:
                    quantity = int(changes["quantity"])
                    if quantity < 0:
                        raise ValueError
                    db.execute("UPDATE inventory SET quantity=?, updated_at=CURRENT_TIMESTAMP WHERE product_id=?", (quantity, product_id))
                db.commit()
        except (ValueError, TypeError):
            return self.send_json({"error": "Price or quantity is invalid."}, 400)
        self.send_json({"id": int(product_id), "message": "Product updated."})

    def do_DELETE(self) -> None:
        path = urlparse(self.path).path.strip("/").split("/")
        if len(path) == 3 and path[:2] == ["api", "products"]:
            if not self.require_role("vendor", "admin"):
                return
            with connect() as db:
                product = db.execute("SELECT vendor_id FROM products WHERE id=?", (path[2],)).fetchone()
                if product is None:
                    return self.send_json({"error": "Product not found."}, 404)
                if self.role() == "vendor" and product["vendor_id"] != self.vendor_id():
                    return self.send_json({"error": "This product belongs to another vendor."}, 403)
                db.execute("UPDATE products SET active=0 WHERE id=?", (path[2],))
                db.commit()
            return self.send_json({"id": int(path[2]), "message": "Product removed from the catalog."})
        if len(path) == 3 and path[:2] == ["api", "categories"]:
            if not self.require_role("admin"):
                return
            with connect() as db:
                try:
                    cursor = db.execute("DELETE FROM categories WHERE id=?", (path[2],))
                    if cursor.rowcount == 0:
                        return self.send_json({"error": "Category not found."}, 404)
                    db.commit()
                except sqlite3.IntegrityError:
                    return self.send_json({"error": "Move or remove products in this category first."}, 409)
            return self.send_json({"id": int(path[2]), "message": "Category removed."})
        self.send_json({"error": "Not found"}, 404)


def main() -> None:
    initialize()
    host, port = "127.0.0.1", 8000
    print(f"MarketDay is ready at http://{host}:{port}")
    print("Demo roles: customer / vendor / admin (no real authentication or payments)")
    ThreadingHTTPServer((host, port), Handler).serve_forever()


if __name__ == "__main__":
    main()
