"""Reconcile one currency per batch. All monetary calculations use minor units."""

import csv
import hashlib
import io
import json
import re
import sqlite3
from collections import defaultdict
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path


class Conflict(ValueError):
    pass


def now():
    return datetime.now(timezone.utc).isoformat()


def parse(text, fields):
    reader = csv.DictReader(io.StringIO(text.lstrip("\ufeff"), newline=""))
    if reader.fieldnames not in (fields, fields + ["date"]):
        raise ValueError("Expected CSV header " + ",".join(fields) + " (optional trailing date)")
    rows = []
    for n, row in enumerate(reader, 2):
        if None in row or any(v is None for v in row.values()):
            raise ValueError(f"Malformed CSV row {n}")
        row = {k: v.strip() for k, v in row.items()}
        if not all(row.values()) or any(len(v) > 120 for v in row.values()):
            raise ValueError(f"Empty or oversized field on row {n}")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/-]*", row["reference"]):
            raise ValueError(f"Invalid reference on row {n}")
        if row["currency"] not in {"INR", "USD", "EUR", "GBP"}:
            raise ValueError(f"Unsupported currency on row {n}")
        if not re.fullmatch(r"(?:0|[1-9][0-9]{0,10})(?:\.[0-9]{1,2})?", row["amount"]):
            raise ValueError(
                f"Use a nonnegative amount with up to two decimals on row {n}"
            )
        if "date" in row:
            try:
                if date.fromisoformat(row["date"]).isoformat() != row["date"]:
                    raise ValueError()
            except ValueError:
                raise ValueError(f"Invalid date on row {n}; use YYYY-MM-DD") from None
        major, _, minor = row.pop("amount").partition(".")
        row["minor"] = int(major) * 100 + int(minor.ljust(2, "0"))
        rows.append(row)
        if len(rows) > 100000:
            raise ValueError("Maximum 100,000 rows per file")
    return rows


def reconcile(orders, settlements):
    if not orders and not settlements:
        raise ValueError("At least one source must contain records")
    if len({r["currency"] for r in orders + settlements}) != 1:
        raise ValueError("Use one currency per batch")
    expected = {}
    for row in orders:
        ref = row["reference"]
        if ref in expected:
            raise ValueError(f"Order reference occurs twice: {ref}")
        expected[ref] = row["minor"]
    payments = defaultdict(list)
    seen = {}
    duplicates = set()
    for row in settlements:
        key = row["settlement_id"]
        if key in seen:
            if seen[key] != row:
                raise ValueError(f"Conflicting entries for settlement {key}")
            duplicates.add(row["reference"])
            continue
        seen[key] = row
        payments[row["reference"]].append(row)
    results = []
    for ref in sorted(expected.keys() | payments.keys()):
        actual = sum(r["minor"] for r in payments[ref])
        delta = actual - expected.get(ref, 0)
        if ref not in expected:
            outcome = "orphan"
        elif not payments[ref]:
            outcome = "missing"
        elif delta < 0:
            outcome = "underpaid"
        elif delta > 0:
            outcome = "overpaid"
        else:
            outcome = "matched"
        repeated = ref in duplicates
        results.append(
            dict(
                reference=ref,
                expected=expected.get(ref, 0),
                received=actual,
                delta=delta,
                outcome=outcome,
                duplicate=repeated,
                ids=[r["settlement_id"] for r in payments[ref]],
                review="open" if repeated or outcome != "matched" else "clear",
            )
        )
    return results


class Store:
    def __init__(self, path):
        self.path = path
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with self.connection() as c:
            c.execute("PRAGMA journal_mode=WAL")
            c.executescript("""
            CREATE TABLE IF NOT EXISTS batches(id TEXT PRIMARY KEY, created TEXT, currency TEXT, order_count INTEGER, settlement_count INTEGER);
            CREATE TABLE IF NOT EXISTS items(batch TEXT, reference TEXT, expected INTEGER, received INTEGER, delta INTEGER, outcome TEXT, duplicate INTEGER, ids TEXT, review TEXT, version INTEGER DEFAULT 0, PRIMARY KEY(batch,reference));
            CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY, batch TEXT, reference TEXT, action TEXT, reviewer TEXT, note TEXT, at TEXT);
            CREATE INDEX IF NOT EXISTS audit_batch ON audit(batch,seq);
            CREATE INDEX IF NOT EXISTS items_review ON items(batch,review);
            CREATE TABLE IF NOT EXISTS sources(batch TEXT PRIMARY KEY, orders_json TEXT NOT NULL, bank_json TEXT NOT NULL, raw_received INTEGER NOT NULL, unique_settlements INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS case_meta(batch TEXT, reference TEXT, assignee TEXT NOT NULL DEFAULT '', priority TEXT NOT NULL DEFAULT 'auto', PRIMARY KEY(batch,reference));
            CREATE TABLE IF NOT EXISTS preferences(batch TEXT PRIMARY KEY, tolerance INTEGER NOT NULL DEFAULT 0, date_window INTEGER NOT NULL DEFAULT 3);
            CREATE TABLE IF NOT EXISTS users(username TEXT PRIMARY KEY, password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','analyst','reviewer')), created TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS sessions(token_hash TEXT PRIMARY KEY, username TEXT NOT NULL, expires INTEGER NOT NULL);
            CREATE INDEX IF NOT EXISTS sessions_expiry ON sessions(expires);
            """)

    @contextmanager
    def connection(self, write=False):
        c = sqlite3.connect(self.path, timeout=10)
        c.row_factory = sqlite3.Row
        try:
            if write:
                c.execute("BEGIN IMMEDIATE")
            yield c
            c.commit()
        finally:
            c.close()

    def import_batch(self, order_csv, bank_csv, reviewer=None):
        orders = parse(order_csv, ["reference", "currency", "amount"])
        bank = parse(bank_csv, ["settlement_id", "reference", "currency", "amount"])
        items = reconcile(orders, bank)
        canonical = [
            sorted(json.dumps(r, sort_keys=True) for r in source)
            for source in (orders, bank)
        ]
        key = hashlib.sha256(json.dumps(canonical).encode()).hexdigest()
        with self.connection(True) as c:
            if c.execute("SELECT 1 FROM batches WHERE id=?", (key,)).fetchone():
                c.execute("INSERT OR IGNORE INTO sources VALUES(?,?,?,?,?)", (
                    key, json.dumps(orders, separators=(",", ":")), json.dumps(bank, separators=(",", ":")),
                    sum(r["minor"] for r in bank), len({r["settlement_id"] for r in bank})
                ))
                return key, False
            c.execute(
                "INSERT INTO batches VALUES(?,?,?,?,?)",
                (key, now(), (orders or bank)[0]["currency"], len(orders), len(bank)),
            )
            c.executemany(
                "INSERT INTO items(batch,reference,expected,received,delta,outcome,duplicate,ids,review) VALUES(?,?,?,?,?,?,?,?,?)",
                [
                    (
                        key,
                        i["reference"],
                        i["expected"],
                        i["received"],
                        i["delta"],
                        i["outcome"],
                        i["duplicate"],
                        json.dumps(i["ids"]),
                        i["review"],
                    )
                    for i in items
                ],
            )
            c.execute("INSERT INTO sources VALUES(?,?,?,?,?)", (
                key, json.dumps(orders, separators=(",", ":")), json.dumps(bank, separators=(",", ":")),
                sum(r["minor"] for r in bank), len({r["settlement_id"] for r in bank})
            ))
            c.execute(
                "INSERT INTO audit(batch,action,reviewer,at) VALUES(?,?,?,?)",
                (key, "imported", reviewer, now()),
            )
        return key, True

    def batches(self):
        with self.connection() as c:
            return [
                dict(r)
                for r in c.execute("SELECT * FROM batches ORDER BY created DESC")
            ]

    def detail(self, key):
        with self.connection() as c:
            c.execute("BEGIN")
            batch = c.execute("SELECT * FROM batches WHERE id=?", (key,)).fetchone()
            if not batch:
                raise KeyError(key)
            items = [
                dict(r)
                for r in c.execute(
                    "SELECT * FROM items WHERE batch=? ORDER BY reference", (key,)
                )
            ]
            meta = {r["reference"]: dict(r) for r in c.execute("SELECT * FROM case_meta WHERE batch=?", (key,))}
            for i in items:
                i["ids"] = json.loads(i["ids"])
                i["assignee"] = meta.get(i["reference"], {}).get("assignee", "")
                i["priority"] = meta.get(i["reference"], {}).get("priority", "auto")
            source = c.execute("SELECT raw_received,unique_settlements FROM sources WHERE batch=?", (key,)).fetchone()
            pref = c.execute("SELECT tolerance,date_window FROM preferences WHERE batch=?", (key,)).fetchone()
            return dict(
                **dict(batch),
                items=items,
                raw_received=source["raw_received"] if source else None,
                unique_settlements=source["unique_settlements"] if source else None,
                tolerance=pref["tolerance"] if pref else 0,
                date_window=pref["date_window"] if pref else 3,
                audit=[
                    dict(r)
                    for r in c.execute(
                        "SELECT * FROM audit WHERE batch=? ORDER BY seq DESC", (key,)
                    )
                ],
                expected=sum(i["expected"] for i in items),
                received=sum(i["received"] for i in items),
                gross_difference=sum(abs(i["delta"]) for i in items),
            )

    def review(self, key, ref, version, action, reviewer, note, reason=""):
        if (
            action not in {"resolve", "reopen"}
            or not isinstance(reviewer, str)
            or not 1 <= len(reviewer.strip()) <= 80
            or not isinstance(note, str)
            or not 3 <= len(note.strip()) <= 500
            or type(version) is not int
        ):
            raise ValueError(
                "Supply reviewer, note (3–500 characters), action and version"
            )
        if not isinstance(reason, str) or len(reason) > 100:
            raise ValueError("Invalid resolution reason")
        if reason:
            note = f"[{reason}] {note.strip()}"
        before, after = (
            ("open", "resolved") if action == "resolve" else ("resolved", "open")
        )
        with self.connection(True) as c:
            row = c.execute(
                "UPDATE items SET review=?,version=version+1 WHERE batch=? AND reference=? AND version=? AND review=?",
                (after, key, ref, version, before),
            )
            if not row.rowcount:
                raise Conflict(
                    "The case changed or this transition is unavailable. Refresh the batch."
                )
            c.execute(
                "INSERT INTO audit(batch,reference,action,reviewer,note,at) VALUES(?,?,?,?,?,?)",
                (key, ref, action, reviewer.strip(), note.strip(), now()),
            )


    def sources(self, key):
        with self.connection() as c:
            row = c.execute("SELECT orders_json,bank_json FROM sources WHERE batch=?", (key,)).fetchone()
            return (json.loads(row[0]), json.loads(row[1])) if row else ([], [])

    def update_case(self, key, ref, version, assignee, priority, reviewer, note, reason=""):
        if type(version) is not int or priority not in {"auto","low","medium","high","critical"}:
            raise ValueError("Invalid case version or priority")
        if not isinstance(assignee, str) or len(assignee) > 80 or not isinstance(note, str) or not 3 <= len(note.strip()) <= 500:
            raise ValueError("Supply assignee and an investigation note (3–500 characters)")
        if not isinstance(reason,str) or len(reason)>100: raise ValueError("Invalid investigation reason")
        if reason: note=f"[{reason}] {note.strip()}"
        assignee = assignee.strip()
        with self.connection(True) as c:
            if assignee and not c.execute("SELECT 1 FROM users WHERE username=? AND role IN ('admin','reviewer')", (assignee,)).fetchone():
                raise ValueError("Assignee must be an existing reviewer or admin")
            changed = c.execute("UPDATE items SET version=version+1 WHERE batch=? AND reference=? AND version=? AND review!='clear'", (key,ref,version))
            if not changed.rowcount:
                raise Conflict("The case changed or cannot be assigned. Refresh the batch.")
            c.execute("INSERT INTO case_meta VALUES(?,?,?,?) ON CONFLICT(batch,reference) DO UPDATE SET assignee=excluded.assignee,priority=excluded.priority", (key,ref,assignee,priority))
            c.execute("INSERT INTO audit(batch,reference,action,reviewer,note,at) VALUES(?,?,?,?,?,?)", (key,ref,"investigate",reviewer,f"Assignee: {assignee or 'unassigned'}; Priority: {priority}; {note.strip()}",now()))

    def configure(self, key, tolerance, date_window, reviewer):
        if type(tolerance) is not int or not 0 <= tolerance <= 100000000 or type(date_window) is not int or not 0 <= date_window <= 30:
            raise ValueError("Tolerance must be 0–1,000,000 major units; date window 0–30 days")
        with self.connection(True) as c:
            if not c.execute("SELECT 1 FROM batches WHERE id=?", (key,)).fetchone():
                raise KeyError(key)
            c.execute("INSERT INTO preferences VALUES(?,?,?) ON CONFLICT(batch) DO UPDATE SET tolerance=excluded.tolerance,date_window=excluded.date_window", (key,tolerance,date_window))
            c.execute("INSERT INTO audit(batch,action,reviewer,note,at) VALUES(?,?,?,?,?)", (key,"configure",reviewer,f"Review tolerance: {tolerance} minor units; date window: {date_window} days",now()))

    def history(self):
        with self.connection() as c:
            return [dict(r) for r in c.execute("""
                SELECT b.id,b.created,b.currency,b.order_count,b.settlement_count,
                SUM(i.expected) expected,SUM(i.received) received,
                SUM(ABS(i.delta)) gross_difference,
                SUM(i.review='open') open_cases,SUM(i.review='resolved') resolved_cases
                FROM batches b JOIN items i ON i.batch=b.id GROUP BY b.id ORDER BY b.created DESC
            """)]
