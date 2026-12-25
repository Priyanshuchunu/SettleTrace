# SettleTrace 2.0
### Payment Reconciliation & Risk Intelligence Platform

SettleTrace reconciles order ledgers against bank settlements at transaction-reference level. It catches discrepancies even when the overall amount balances. Financial records are immutable during case review: resolving an exception records a decision, not a payment or an accounting adjustment.

## Quick start on Windows

1. Extract the ZIP into a new directory (do not overwrite an existing installation).
2. Install Python 3.10+ if needed. No third-party packages are required for the core application.
3. Double-click **Start-SettleTrace.cmd**. Alternatively, open the project in VS Code and run:

```powershell
python app.py --demo --open-browser
```

4. Visit **http://127.0.0.1:8086** and sign in.

| Demo username | Password | Capabilities |
| --- | --- | --- |
| admin | SettleTraceDemo123 | All actions, including accounts |
| analyst | SettleTraceDemo123 | Imports, matching policy, viewing and exports |
| reviewer | SettleTraceDemo123 | Investigation and review, viewing and exports |

**Demo mode is only for local synthetic data.** It binds to loopback and uses a separate `data/demo.db`. Do not put real payment data in demo mode or expose demo credentials on a network.

### Secure local mode (real use / existing database)

Double-click `Start-Secure.cmd` or run:

```powershell
python app.py --open-browser
```

At first launch, create an admin password of at least 12 characters in the terminal. Then sign in as `admin`. The admin can create analyst and reviewer accounts from Settings. By default, non-demo mode uses `data/ledger.db`.

For v1 migration: back up the old DB (stop the old server first), copy it into the new installation's `data/ledger.db`, and run **secure mode**, not demo mode. The new tables are created automatically. Existing batch IDs, items, review versions and audit histories are preserved. Old batches show raw bank totals as unavailable until their exact original CSVs are reimported; do not guess the duplicate amount.

## Interview demo (3–5 minutes)

1. Sign in as admin and click **Load sample batch**.
2. Compare expected and deduplicated received total: both INR 3,065.49. Net difference is zero, but gross discrepancy is INR 251.00. Five cases are open.
3. Open `INV-103`: expected 500, received 450, difference −50. Assign the reviewer and save an investigation note. Reopen the case detail, resolve it, then revisit dashboard: open case count drops, but gross and net stay the same.
4. Show Audit History and demonstrate reopening the case. Export the PDF report and CSV ledger.
5. Import **Advanced demo**; open Smart Matching and click **Find suggestions**. Inspect `INV-412` versus `INV412`, an equal-amount candidate one day apart. Suggestions are advisory, never auto-approved.
6. Ask the Financial Assistant why gross differs from net, which payments are missing, or to explain a reference.
7. Optionally install ML dependencies, load **ML sample batch** and run Isolation Forest from Risk Intelligence.

### Expected classic sample results

| Reference | Expected (INR) | Received (INR) | Delta (INR) | Finding |
|---|---:|---:|---:|---|
| INV-101 | 1250.00 | 1250.00 | 0 | Matched |
| INV-102 | 900.00 | 900.00 | 0 | Matched: split |
| INV-103 | 500.00 | 450.00 | -50.00 | Underpaid |
| INV-104 | 240.00 | 290.00 | +50.00 | Overpaid |
| INV-105 | 75.50 | 0 | -75.50 | Missing |
| INV-106 | 99.99 | 99.99 | 0 | Duplicate ID flagged |
| INV-999 | 0 | 75.50 | +75.50 | Orphan |

Raw bank amount: 3,165.48; repeated settlement amount excluded: 99.99. Matched-order rate = 3/6 = 50%, including a balanced but duplicate-flagged reference. Clear cases = 2; a matched amount is not necessarily free from exceptions. Resolved cases remain in financial discrepancy totals.

## Features

- Responsive financial dashboard, dark/light mode, exact expected/received/net/gross totals, raw and deduplicated bank totals, charts, matched-order and resolution rates, recent same-currency batch history.
- Import validation, support for one two-decimal currency per batch (INR, USD, EUR, GBP), optional transaction dates, split aggregation, duplicate handling and idempotent imports.
- Case search, filters, pagination, priority, reviewer assignment, investigation notes, resolution reasons, resolve/reopen, and versioned concurrent updates.
- Explainable risk scores, batch-relative IQR amount outlier indicator, severity and manual priority. Scores are heuristics, not probabilities of fraud.
- Bounded fuzzy reference suggestions for missing order/orphan pairs, amount tolerance, optional date window, review-only confidence. Exact differences never disappear because of tolerance. Candidate confidence is heuristic, not calibrated probability.
- Optional Isolation Forest. Core app remains dependency-free.
- Read-only deterministic financial assistant. No paid API or external LLM needed.
- Full and filtered CSV, case-only CSV, audit CSV, portable PDF summary (first 100 risk-ranked exception references; use CSV for the full ledger).
- Local authentication, server-side role checks, PBKDF2-HMAC-SHA256 password hashes with unique salts, hashed expiring sessions, HTTP-only strict same-site session cookies, basic login throttling, origin/host checks, CSP, request validation and CSV export formula protection.
- Dockerfile, GitHub Actions test workflow, reproducible benchmark and automated tests.

## Architecture

```
Order ledger CSV + Bank CSV
        │
        ▼
Parser & validation ── integer minor units / single currency
        │
        ▼
Exact reference matching ── split aggregation / duplicate IDs
        │
        ▼
SQLite atomic batch / normalized source retention
        │
        ├─ Financial analytics + risk rules + candidate suggestions
        ├─ Case workflow (version checks / transaction / audit event)
        ├─ Optional Isolation Forest + deterministic Q&A
        └─ Authenticated HTTP API → responsive HTML/CSS/JS workspace
```

### Main code

| File | Responsibility |
|---|---|
| settle.py | CSV validation, reconciliation, transaction-safe SQLite store |
| intelligence.py | Financial metrics, risk scoring, smart suggestions, Q&A, optional model |
| security.py | Password hashing, accounts, session lifecycle |
| reports.py | Filtered CSV and PDF export |
| app.py | Threaded local HTTP API, permissions, validation and CLI |
| index.html / style.css / dashboard.js | Responsive operator workspace, charts, filters, forms |
| test_settle.py / test_upgrade.py | Original invariant tests plus new feature tests |
| tests/frontend-smoke.cjs | Dependency-free JS/DOM contract test, not a real browser |
| benchmark.py | Repeatable measured imports, 10k and 100k orders and bank rows |

### Database schema

- `batches` — content hash, timestamp, currency and source row counts.
- `items` — reference, minor-unit expected/received/delta, finding, duplicate flag, settlement IDs, review state/version. Primary key (batch, reference).
- `sources` — normalized source rows including dates and multiplicity, raw total, distinct settlement count.
- `case_meta` — assignee, manual priority.
- `preferences` — per-batch amount tolerance (minor units) and date window.
- `audit` — append-only through app interface; action, reference, authenticated actor, note and UTC timestamp.
- `users` / `sessions` — password hashes, roles, hashed session credentials and expiry.

### Matching algorithm

1. Strict header/field validation and integer minor-unit conversion (100 paise = 1 INR). Optional ISO date.
2. Reject duplicate order references, unsupported/mixed currencies, malformed rows and conflicting uses of a bank settlement ID.
3. Count repeated identical bank IDs once. Aggregate separate IDs for each reference (split payment).
4. Compare exact reference amounts: expected vs received; delta = received − expected. Missing and orphan are explicit findings (including zero-value rows).
5. Flag all non-matches and repeated IDs for review. Content hash includes normalized rows and multiplicity; reorder/reimport preserves case history.
6. Compute net difference = received − expected; gross = sum(abs(delta)). These metrics do not change when a reviewer flags or resolves a case.
7. Smart matching searches missing orders against orphan deposits, using amount tolerance, normalized reference similarity and optional date gap. Results are bounded to prevent quadratic searches. No automatic ledger mutation.

### Optional ML

```powershell
python -m pip install -r requirements-ml.txt
```

The data must contain at least 30 references. Load the ML demo dataset (120 orders, 121 reconciled references). The model is fitted on the selected batch with features for expected amount, received amount, relative absolute gap, split count and duplicate flag. A negative decision function denotes an outlier; the output is exploratory, not ground-truth fraud classification. The demonstration has synthetic data only; no claimed accuracy.

### API

See [docs/API.md](docs/API.md) for routes, parameters, roles and metric definitions. Cookie-based session is required for authenticated endpoints; large integers are emitted as decimal strings if they exceed JavaScript safe integer range.

## Verification

```powershell
python -m unittest -v
node --check dashboard.js
node tests/frontend-smoke.cjs
python benchmark.py
```

Node is optional and needed only for the frontend smoke check. The app itself does not require Node, NPM or a web framework. See `test-results.txt`, `docs/frontend-check.txt`, `docs/ml-verification.json`, and `benchmark-results.json`.

Measured Linux environment, Python 3.12.16, five fresh-database runs each: parsing, exact matching, retention of normalized source rows, SQLite commit. Timing excludes HTTP transfer, reading result detail, risk scoring and UI rendering. See benchmark JSON for exact runs and verified counts. Original Windows v1 results are retained separately; comparisons across environments are not speedup claims.

Live visual browser verification was unavailable here because the Chromium executable was missing. The frontend smoke test validates IDs and logic against real Store-generated data using a mock DOM/API, not actual rendering. HTTP integration tests run an actual local server. PDF structure and text extraction were verified. Docker/Windows launcher and GitHub-hosted CI execution are supplied but not executed here.

## Docker (optional; local only)

Build and run in secure mode. Set a strong password in your shell environment, do not commit it to Git:

```powershell
docker build -t settletrace:2 .
$env:SETTLE_ADMIN_PASSWORD = Read-Host "Create a strong admin password"
docker run --rm -p 127.0.0.1:8086:8086 -e SETTLE_ADMIN_PASSWORD -v settletrace-data:/app/data settletrace:2
```

Open http://127.0.0.1:8086, login with admin and the password you set. In Linux/macOS, export the environment variable before the same docker run command. For remote HTTPS, configure a reverse proxy, allow the proxy hostname via SETTLE_ALLOWED_HOSTS and enable --secure-cookie. Do not expose this prototype directly to the Internet.

## Limits & production considerations

This portfolio application is local-first, not a production banking system. No money movement, automated adjustments, refunds, tax/fee/FX accounting, cross-currency reconciliation, or compliance claims. Missing/orphan candidates are advisory, not approved links. Review decisions and notes are append-only through the application, but SQLite files can be modified by a privileged OS user. Real deployment needs independent financial validation, HTTPS, secrets/identity management, external tamper-resistant audit, backup/restore, access isolation, retention policies, monitoring, load testing and security review. All authenticated roles can view all batches; role restrictions apply to import, configuration, review and user creation. Assignment is workflow metadata, not a per-case authorization boundary. Source rows stored in SQLite are normalized, not byte-for-byte originals. Limits: 100,000 rows per CSV, 64 MiB JSON request, 30 MiB combined browser files.
