"""Import price quotes from an authorized partner JSON feed.

This intentionally does not scrape protected consumer apps or automate CAPTCHAs.
"""

from __future__ import annotations

import json
import os
import sqlite3
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from math import isfinite
from pathlib import Path
from urllib.parse import urljoin, urlsplit

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "marketplace.db"
MAX_RETRIES = 3
MAX_BODY_BYTES = 5_000_000


def fetch_feed(url: str, token: str | None) -> dict:
    headers = {"Accept": "application/json", "User-Agent": "GoodCart/1.0 authorized-feed-importer"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    origin = urlsplit(url)
    current_url = url
    visited: set[str] = set()
    products: list[dict] = []
    total_bytes = 0
    for _page in range(100):
        parsed_url = urlsplit(current_url)
        if (parsed_url.scheme, parsed_url.netloc) != (origin.scheme, origin.netloc):
            raise RuntimeError("Paginated feed links must stay on the authorized feed origin")
        if current_url in visited:
            raise RuntimeError("Feed pagination returned a repeated page link")
        visited.add(current_url)
        payload = None
        for attempt in range(MAX_RETRIES):
            request = urllib.request.Request(current_url, headers=headers)
            try:
                with urllib.request.urlopen(request, timeout=15) as response:
                    if response.status != 200:
                        raise RuntimeError(f"Feed returned HTTP {response.status}")
                    raw = response.read(MAX_BODY_BYTES + 1)
                    if len(raw) > MAX_BODY_BYTES:
                        raise RuntimeError("Feed page exceeded the 5 MB limit")
                    total_bytes += len(raw)
                    if total_bytes > 20_000_000:
                        raise RuntimeError("Paginated feed exceeded the 20 MB total limit")
                    payload = json.loads(raw)
                    if not isinstance(payload, dict) or not isinstance(payload.get("products"), list):
                        raise RuntimeError("Each feed page must contain a products array")
                    break
            except urllib.error.HTTPError as error:
                if error.code == 429 or 500 <= error.code < 600:
                    if attempt + 1 == MAX_RETRIES:
                        raise RuntimeError(f"Feed remained unavailable after {MAX_RETRIES} attempts (HTTP {error.code})") from error
                    try:
                        delay = min(max(int(error.headers.get("Retry-After", "1")), 1), 5)
                    except ValueError:
                        delay = min(2 ** attempt, 5)
                    time.sleep(delay)
                    continue
                if error.code in (401, 403):
                    raise RuntimeError("Feed authorization failed; confirm your partner access and token") from error
                raise RuntimeError(f"Feed returned HTTP {error.code}") from error
            except (urllib.error.URLError, TimeoutError) as error:
                if attempt + 1 == MAX_RETRIES:
                    reason = error.reason if hasattr(error, "reason") else error
                    raise RuntimeError(f"Feed unavailable after {MAX_RETRIES} attempts: {reason}") from error
                time.sleep(min(2 ** attempt, 5))
        if payload is None:
            raise RuntimeError("Feed import ended unexpectedly")
        products.extend(payload["products"])
        next_page = payload.get("next")
        if not next_page:
            return {"products": products}
        if not isinstance(next_page, str):
            raise RuntimeError("Feed pagination 'next' value must be a URL")
        current_url = urljoin(current_url, next_page)
    raise RuntimeError("Feed exceeded the 100-page import limit")


def normalized(value: object) -> str:
    return " ".join(str(value or "").casefold().split())


def resolve_product(db: sqlite3.Connection, platform_id: int, record: dict, explicit_map: dict[str, int]) -> int | None:
    sku = str(record.get("sku", "")).strip()
    mapped_id = explicit_map.get(f"{platform_id}:{sku}")
    if mapped_id is None and sku:
        row = db.execute("SELECT product_id FROM external_product_refs WHERE platform_id=? AND external_sku=?",
                         (platform_id, sku)).fetchone()
        mapped_id = row[0] if row else None
    if mapped_id is not None:
        exists = db.execute("SELECT 1 FROM products WHERE id=? AND active=1", (mapped_id,)).fetchone()
        return mapped_id if exists else None
    if not all(record.get(key) for key in ("name", "brand", "size")):
        return None
    rows = db.execute("SELECT id, name, brand, size FROM products WHERE active=1").fetchall()
    matches = [row[0] for row in rows if normalized(row[1]) == normalized(record["name"])
               and normalized(row[2]) == normalized(record["brand"])
               and normalized(row[3]) == normalized(record["size"])]
    return matches[0] if len(matches) == 1 else None


def import_feed(platform: str, payload: dict, explicit_map: dict[str, int]) -> tuple[int, int]:
    with sqlite3.connect(DB_PATH) as db:
        db.execute("PRAGMA foreign_keys = ON")
        platform_row = db.execute("SELECT id FROM platforms WHERE name=?", (platform,)).fetchone()
        if platform_row is None:
            raise RuntimeError(f"Platform '{platform}' is not configured in the database")
        platform_id = platform_row[0]
        inserted = skipped = 0
        updated_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for record in payload["products"]:
            if not isinstance(record, dict):
                skipped += 1
                continue
            product_id = resolve_product(db, platform_id, record, explicit_map)
            try:
                price = float(record["price"])
                list_price = float(record["list_price"]) if record.get("list_price") is not None else None
                if not isfinite(price) or price < 0 or (list_price is not None and (not isfinite(list_price) or list_price < 0)):
                    raise ValueError
                available = int(bool(record.get("available", True)))
            except (KeyError, TypeError, ValueError):
                product_id = None
            if product_id is None:
                skipped += 1
                continue
            sku = str(record.get("sku", "")).strip()
            if sku:
                db.execute("""INSERT INTO external_product_refs (platform_id, external_sku, product_id)
                    VALUES (?, ?, ?) ON CONFLICT(platform_id, external_sku)
                    DO UPDATE SET product_id=excluded.product_id""", (platform_id, sku, product_id))
            db.execute("""INSERT INTO product_prices (product_id, platform_id, price, list_price, available, last_updated)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(product_id, platform_id) DO UPDATE SET price=excluded.price,
                list_price=excluded.list_price, available=excluded.available, last_updated=excluded.last_updated""",
                       (product_id, platform_id, price, list_price, available, updated_at))
            inserted += 1
        db.commit()
    return inserted, skipped


def main() -> None:
    url = os.environ.get("GOODCART_FEED_URL", "").strip()
    platform = os.environ.get("GOODCART_PLATFORM", "").strip()
    if not url or not platform:
        raise SystemExit("Set GOODCART_FEED_URL and GOODCART_PLATFORM to an authorized JSON feed before running.")
    try:
        explicit_map = json.loads(os.environ.get("GOODCART_PRODUCT_MAP", "{}"))
        if not isinstance(explicit_map, dict) or any(not isinstance(value, int) for value in explicit_map.values()):
            raise ValueError
    except (json.JSONDecodeError, ValueError):
        raise SystemExit("GOODCART_PRODUCT_MAP must be a JSON object mapping '<platform_id>:<external_sku>' to integer product IDs.")
    payload = fetch_feed(url, os.environ.get("GOODCART_FEED_TOKEN"))
    inserted, skipped = import_feed(platform, payload, explicit_map)
    print(f"{platform}: updated {inserted} quote(s); skipped {skipped} unmatched or invalid record(s).")


if __name__ == "__main__":
    main()
