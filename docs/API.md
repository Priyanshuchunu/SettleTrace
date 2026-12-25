# SettleTrace API v2

Local base URL: `http://127.0.0.1:8086/api`. POST bodies use JSON and same-origin requests. Authentication uses the HttpOnly session cookie from login. Responses are JSON except exports.

| Method | Route | Role | Purpose |
|---|---|---|---|
| GET | /session | Public | Current session and demo state |
| POST | /login | Public | username, password |
| POST | /logout | Any signed-in | End session |
| POST | /password | Signed-in | current, new (12+ chars) |
| GET | /users | Signed-in | Reviewer/user directory (no hashes) |
| POST | /users | Admin | username, password, role |
| GET | /batches | Signed-in | Batch list |
| GET | /history | Signed-in | Batch-level metrics |
| POST | /sample | Admin, Analyst | sample: classic, advanced or ml |
| POST | /import | Admin, Analyst | orders and bank: UTF-8 CSV strings |
| GET | /batches/:id | Signed-in | Reconciled items, audit, metrics, risk evidence |
| POST | /configure | Admin, Analyst | batch, tolerance (minor units), date_window (days) |
| GET | /batches/:id/suggestions | Signed-in | Bounded candidate pairs |
| POST | /investigate | Admin, Reviewer | batch, reference, version, assignee, priority, reason, note |
| POST | /review | Admin, Reviewer | batch, reference, version, action (resolve/reopen), reason, note |
| POST | /ask | Signed-in | batch, question (1–400 chars) |
| POST | /anomalies | Signed-in | batch, optional Isolation Forest analysis |
| GET | /batches/:id/export | Signed-in | CSV; optional q, outcome, review, severity, cases=1 |
| GET | /batches/:id/audit | Signed-in | Audit CSV |
| GET | /batches/:id/report | Signed-in | PDF report |

Review actor is derived from the authenticated account, not the body. Every case mutation checks version; a stale version returns HTTP 409. Exact financial evidence remains immutable. Errors are JSON with an error message: 400 invalid request, 401 unauthenticated, 403 forbidden/host/origin mismatch, 404 unknown resource, 409 stale transition, 415 wrong content type, 429 throttled, 500 unexpected service error.

All amounts in API and CSV exports are minor units (e.g., 125050 = INR 1,250.50). API integers outside JavaScript safe range are decimal strings. Batch raw_received may be null for legacy batches with missing source retention; reimport the original CSVs to recover it. Amount breakdown is absolute difference by outcome. Duplicate excess = raw bank amount minus unique bank amount. Duplicate case count counts affected references; duplicate row count counts repeated rows. Matched-order rate = matched order references / order_count; a matched duplicate case is still flagged. Resolution rate = resolved / (open + resolved), undefined when no case exists.

## Example source CSV headers

Orders: `reference,currency,amount`
Bank: `settlement_id,reference,currency,amount`

Both can have an optional trailing `date` column in ISO format. Supported currencies INR, USD, EUR, GBP. Each batch is single-currency. Negative amounts or precision above 2 decimal places are rejected. Exactly repeated identical settlement rows count once and are flagged. Conflicting settlement ID rows reject the batch atomically.

## Example API import using Python

```python
import json
from urllib.request import build_opener, HTTPCookieProcessor, Request
from pathlib import Path

opener = build_opener(HTTPCookieProcessor())
def post(route, body):
    request = Request("http://127.0.0.1:8086/api/" + route,
        data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    return json.load(opener.open(request))

# Local demo only; use secure credentials outside the demo database.
post("login", {"username": "admin", "password": "SettleTraceDemo123"})
batch = post("import", {
    "orders": Path("examples/orders.csv").read_text(),
    "bank": Path("examples/bank.csv").read_text()
})
print(batch)
```
