# GoodCart

A local, full-stack technical-assessment demo for quick-commerce price comparison and a multi-vendor grocery marketplace. It runs on Python's standard library and SQLite; no package installation is required.

## Run it

From this folder:

```powershell
python server.py
```

Open <http://127.0.0.1:8000>. Stop the server with Ctrl+C. The first run creates `marketplace.db` and seeds five grocery products, three comparison platforms, two approved vendors, and one pending vendor application. The database persists between runs. To restart with fresh demo state, stop the server and remove `marketplace.db` yourself.

The top-right role selector changes demo identities:

- Customer: compare prices, shop, check out, see order history, apply to sell.
- Green Basket: manage its products, stock, and orders.
- Daily Pantry: the second independent vendor account.
- Admin: approve vendors, manage categories and listings, and see split orders and commission.

All checkout and payment states are simulated. No real payment is collected.

## Implemented

- Product search, category filtering, and price/name sorting.
- Blinkit, Zepto, and Instamart comparison quotes; best available price, discount, availability, source, and update time.
- Five marketplace products from two vendors, cart quantity controls, inventory checks, and customer order history.
- Vendor applications, admin approval/rejection, vendor-owned product create/edit/soft-delete, inventory updates, and order status changes.
- Vendor-wise order splitting at checkout, demo payment records, and a 10% commission ledger entry per vendor order.
- REST-style JSON endpoints and a relational SQLite schema with foreign keys and basic input/role validation.
- `feed_ingest.py` for partner-authorized JSON catalog/price feeds. It follows same-origin `next` links (up to 100 pages and 20 MB), retries rate limits/transient errors, uses exact provider SKU mappings first, and only falls back to an exact brand/name/size match; ambiguous or invalid records are skipped.

## API overview

The server is intentionally small and uses Python's `http.server` for local demonstration.

| Method | Path | Purpose | Demo role |
| --- | --- | --- | --- |
| GET | `/api/health` | Health and mode | Public |
| GET | `/api/state` | Catalog, quotes, vendors, categories, and demo orders | Public demo data |
| POST | `/api/orders` | Validate stock and split checkout by vendor | Customer |
| POST | `/api/products` | Add a listing to the current vendor | Vendor |
| PATCH | `/api/products/{id}` | Edit name, price, quantity, or active status | Owning vendor / admin |
| DELETE | `/api/products/{id}` | Soft-delete a listing | Owning vendor / admin |
| POST | `/api/vendors` | Submit a vendor application | Customer |
| PATCH | `/api/vendors/{id}` | Approve or reject a vendor | Admin |
| POST | `/api/categories` | Create a category | Admin |
| DELETE | `/api/categories/{id}` | Delete an unused category | Admin |
| PATCH | `/api/orders/{id}` | Advance an order status | Owning vendor / admin |

Demo bearer tokens are hard-coded in the browser and server (`demo-customer`, `demo-vendor`, `demo-vendor-2`, `demo-admin`). They demonstrate route checks only; they are not authentication. `/api/state` intentionally exposes seeded demo orders to all local users. Never deploy this configuration with real customer data.

## Data model

`schema.sql` defines users, vendors, categories, products, inventory, platforms, external product references, product prices, orders, order items, payments, and commissions. Product price observations are unique by product/platform. External SKU references support curated cross-platform identity mapping. A customer cart can contain multiple vendors; checkout creates one order per vendor, snapshots item prices, decrements stock, and records the payment and commission rows in one SQLite transaction.

For production, separate customer-facing catalog and order APIs, enforce vendor ownership from a verified server-side identity, add database migrations, use PostgreSQL, and make checkout idempotent and concurrency-safe.

## Permitted data collection approach

The seeded comparison values are mock snapshots for the assignment. The project does **not** bypass Cloudflare, CAPTCHAs, app protections, or access controls. Do not scrape Blinkit, Zepto, or another service unless you have written authorization and a permitted interface for the intended use.

Preferred collection order:

1. Use a licensed/partner API, merchant feed, affiliate feed, or other source that explicitly allows price and availability use. `feed_ingest.py` is the integration point for an authorized JSON endpoint.
2. Ask the provider for stable product identifiers (GTIN/barcode, provider SKU), field definitions, quotas, and update rights. Maintain an explicit `GOODCART_PRODUCT_MAP` for provider SKU to internal product ID. Names alone are not a safe identity key.
3. Run the importer on a schedule within the provider's documented rate limit. Respect `Retry-After`, back off on temporary failures, log skipped/mismatched records, and publish the source timestamp and location for every observation.
4. If a partner explicitly authorizes browser automation, use Playwright only for the documented pages and permitted rate. Stop on access denial, CAPTCHA, or challenge; do not evade it. Parse a provided JSON response/feed where possible rather than scraping rendered markup.

If the partner provides an authorized HTML catalog instead of JSON, a conventional `requests` client with timeouts and documented pagination plus BeautifulSoup parsing can be used for that permitted page. This project does not include an HTML scraper because no provider authorization or HTML contract was supplied. Do not use browser automation, API reverse engineering, CAPTCHA solving, or Cloudflare workarounds to get around access restrictions.

The importer expects JSON shaped like:

```json
{
  "products": [
    {
      "sku": "provider-item-123",
      "name": "Amul Taaza Toned Milk",
      "brand": "Amul",
      "size": "500 ml",
      "price": 32,
      "list_price": 35,
      "available": true
    }
  ]
}
```

For paginated feeds, each page may include a `next` URL. The importer follows only links on the original scheme/host and rejects repeated links, off-origin links, and feeds over the page/size limits.

Configure the importer in PowerShell using values supplied by an authorized provider:

```powershell
$env:GOODCART_FEED_URL = "https://partner.example.test/catalog.json"
$env:GOODCART_PLATFORM = "Blinkit"
$env:GOODCART_FEED_TOKEN = "<provider-issued-token>"
$env:GOODCART_PRODUCT_MAP = '{"1:provider-item-123":1}'
python feed_ingest.py
```

Platform IDs are in the local `platforms` table (inspect with SQLite). Do not commit credentials or tokens. The importer supports a bearer token, 15-second timeout, 5 MB response cap, bounded retries for HTTP 429/5xx/network errors, `Retry-After`, price validation, exact identity matching, and an upsert of the latest observation. The provider feed must include its own durable terms/permissions; this sample does not grant data rights.

## GitHub and deployment handoff

No repository, account, commit, credential, or deployment target was provided, so this workspace has not been published or deployed. To finish that part:

1. Review the demo and update the business name, delivery location, categories, sample products, and permitted data sources.
2. Create a GitHub repository under your account, initialize Git in this folder, review the staged diff, then push using your own GitHub authentication. Keep `.env`, provider credentials, and the SQLite database out of version control.
3. Replace demo tokens with hashed-password login or an identity provider, role-based authorization, CSRF protections, secure sessions/JWT rotation, input/rate limiting, and audit logs.
4. Move to managed PostgreSQL, add migrations/backups, payment-provider webhooks, idempotency keys, tax/shipping rules, and a real vendor settlement process.
5. Deploy the API and frontend behind HTTPS, configure secret storage and monitoring, set data retention/privacy policies, and confirm provider permissions before enabling any feed job.
6. Add automated tests, CI, accessibility checks, and a mobile app client (the JSON API is the intended shared backend).

## Assessment coverage / remaining work

| Area | Demo status | Still required for real launch |
| --- | --- | --- |
| Price comparison | Search, compare, sort/filter, availability and timestamps with seeded values | Authorized live provider feed, location-aware quotes, real image rights, freshness SLA |
| Multi-vendor marketplace | Customer, two vendors, admin, catalog, cart, split orders, commission ledger | Secure identity, vendor onboarding verification, real payment/escrow/settlements, shipping and refunds |
| Backend and database | SQLite schema, REST-style routes, foreign keys, input validation, demo role checks | Production auth, API tests, migrations, concurrency-safe stock reservation, privacy controls |
| AI and GitHub | This codebase and README are ready for review | Candidate should explain tradeoffs, create/push their own repo, commit changes, and disclose the AI tools they actually used |
| Technical explanation | Architecture, schema, endpoints, ingestion and limitations documented here | Walk through code and tradeoffs live; no claim of real scraping or provider authorization is made |

There is no generative AI provider connected to the runtime product yet. No model credentials or desired AI workflow were provided, so this demo uses transparent price/savings calculations instead of pretending deterministic rules are an LLM. A real AI assistant still needs a chosen provider/model, privacy policy for customer prompts, server-side secrets, cost/rate limits, and a clearly scoped UX such as basket planning or natural-language product matching.

## Account-independent work completed

- Added a FastAPI serverless entrypoint for Vercel at `api/index.py`.
- Added `vercel.json`, `requirements.txt`, and `.env.example`.
- Added password hashing and verification with PBKDF2-SHA256 in `auth.py`.
- Added an optional Stripe PaymentIntent helper in `payments.py` and `/api/payments/payment-intent`.
- Preserved the standard-library local server and SQLite demo workflow.
- Added serverless health and state endpoints that pass direct request tests.

## Account-dependent work still required

- Create the GitHub repository and push this project; no GitHub account or CLI authentication was available.
- Import to Vercel and add environment variables through the Vercel dashboard.
- Add a managed database for production persistence; Vercel filesystem storage is ephemeral.
- Obtain authorized provider feeds and configure `GOODCART_FEED_URL`, `GOODCART_PLATFORM`, `GOODCART_FEED_TOKEN`, and SKU mappings.
- Create Stripe keys, if real payments are needed, and configure webhooks and settlement rules.
- Replace demo role tokens with real sessions or an identity provider before accepting real customer data.
- Add production HTTPS, monitoring, backups, privacy policies, and deployment-domain configuration.

## Notes

- `marketplace.db` is generated locally and should not be committed.
- The comparison feed is static until an authorized importer run updates it.
- This project remains an assessment prototype until real authentication, database persistence, provider authorization, and payment settlement are configured.
# -goodcart-marketplace
