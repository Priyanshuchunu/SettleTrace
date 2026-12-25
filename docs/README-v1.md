# SettleTrace Â· Settlement reconciliation desk

Two totals can agree while individual customers have missing or incorrect settlements. SettleTrace compares an order ledger against a bank export by reference, isolates exceptions, and records the review decision separately from the financial evidence.

![Settlement desk](v1-dashboard.png)

## Start on Windows

Extract the release ZIP, open the directory containing app.py in VS Code and run:

```powershell
python app.py
```

Open **http://127.0.0.1:8086** and click **Load sample batch**. Python 3.10+ is sufficient. Start-SettleTrace.cmd provides the same entry point.

## Demo with a result you can check

Both sample files total INR 3,065.49 after repeated bank IDs are counted once. The dashboard still shows five open cases and INR 251.00 gross difference. INV-103 is short by 50, INV-104 is over by 50, INV-105 is missing 75.50, and an orphan bank deposit adds 75.50. INV-106 balances but has a repeated settlement ID. INV-102 demonstrates a legitimate split settlement across two distinct bank IDs.

Open INV-103, inspect its settlement IDs, enter a reviewer and note, then resolve it. The open-case count drops to four. The financial difference stays visible. Reimport the same files in another order and the original review history is retained. Export CSV for row-level results in minor units.

## Guarantees and limits

- Integer minor units preserve exact arithmetic for supported two-decimal currencies. Each batch is single-currency and accepts nonnegative amounts.
- Duplicate order references and conflicting uses of a bank ID reject the entire batch. Identical repeated bank entries count once and flag the corresponding case.
- A content hash covers normalized source rows including their multiplicity. The batch and case inserts commit atomically. A repeated import opens the same batch.
- A review transition checks both its expected state and version in a SQLite write transaction. Two concurrent reviewers cannot silently overwrite each other. The audit entry commits with the transition.
- The local console assumes trusted operators. Reviewer names are self-reported. This prototype performs reconciliation and review recording only. Production adoption would require authenticated roles, immutable source retention, tamper-resistant auditing, backups, and explicit refund, fee and foreign-exchange policies.
- Exact reference matching is intentional. Ambiguous records stay visible to a reviewer. The import limit is 20,000 rows per source and 4 MiB per request.

## Verification

Run `python -m unittest -v`. Tests cover offsetting discrepancies, split and duplicate deposits, rejected imports, currency precision, idempotent reimport, and concurrent case decisions. examples/ contains the same editable CSV inputs used in the demo.

## Code

settle.py contains validation, matching and transactional storage. app.py exposes the local HTTP API. index.html provides the operator workspace. SQLite data is created in data/ on first launch.


## Measured import workload

Run `python benchmark.py` to reproduce five fresh-database imports, each with 10,000 orders and 10,000 settlements. The local median was 0.3071 seconds for parsing, matching and database commit. Every trial independently checked 100 open exceptions. Timing excludes HTTP transfer, rendering and subsequent reads. See ../benchmark-results-v1.json for individual timings.
