from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request

STRIPE_API = "https://api.stripe.com/v1"


def create_payment_intent(amount_paise: int, currency: str = "inr", idempotency_key: str | None = None) -> dict:
    secret = os.getenv("STRIPE_SECRET_KEY", "").strip()
    if not secret:
        raise RuntimeError("STRIPE_SECRET_KEY is not configured")
    if amount_paise < 100:
        raise ValueError("Payment amount must be at least 1 INR")

    data = urllib.parse.urlencode({
        "amount": amount_paise,
        "currency": currency,
        "automatic_payment_methods[enabled]": "true",
    }).encode("utf-8")
    request = urllib.request.Request(
        f"{STRIPE_API}/payment_intents",
        data=data,
        headers={"Authorization": f"Bearer {secret}"},
        method="POST",
    )
    if idempotency_key:
        request.add_header("Idempotency-Key", idempotency_key)
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.loads(response.read())
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", "replace")
        raise RuntimeError(f"Payment provider returned HTTP {error.code}: {detail}") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise RuntimeError("Payment provider is unavailable") from error
