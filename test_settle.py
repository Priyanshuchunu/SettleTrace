import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from settle import Store, Conflict

ROOT = Path(__file__).parent


class SettlementTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = Store(Path(tmp.name) / "test.db")
        self.orders = (ROOT / "examples/orders.csv").read_text()
        self.bank = (ROOT / "examples/bank.csv").read_text()

    def batch(self):
        return self.store.import_batch(self.orders, self.bank)[0]

    def test_balancing_errors_are_visible(self):
        b = self.store.detail(self.batch())
        self.assertEqual(b["expected"], b["received"])
        self.assertEqual(b["gross_difference"], 25100)
        self.assertEqual(sum(i["review"] == "open" for i in b["items"]), 5)

    def test_split_and_duplicate(self):
        rows = {i["reference"]: i for i in self.store.detail(self.batch())["items"]}
        self.assertEqual(rows["INV-102"]["ids"], ["PAY-02", "PAY-03"])
        self.assertEqual(rows["INV-102"]["review"], "clear")
        self.assertEqual(rows["INV-106"]["received"], 9999)
        self.assertEqual(rows["INV-106"]["duplicate"], 1)

    def test_atomic_rejection(self):
        with self.assertRaises(ValueError):
            self.store.import_batch(self.orders, self.bank + "PAY-01,INV-101,INR,1\n")
        self.assertEqual(self.store.batches(), [])

    def test_invalid_precision_and_currency(self):
        for bad in [
            self.bank.replace("99.99", "99.999"),
            self.bank.replace("INR", "USD"),
        ]:
            with self.assertRaises(ValueError):
                self.store.import_batch(self.orders, bad)

    def test_reordered_import_preserves_reviews(self):
        key = self.batch()
        self.store.review(
            key, "INV-103", 0, "resolve", "tester", "Bank entry inspected"
        )
        head, *rest = self.bank.splitlines()
        self.assertEqual(
            self.store.import_batch(self.orders, "\n".join([head, *reversed(rest)])),
            (key, False),
        )
        self.assertEqual(self.store.detail(key)["audit"][0]["action"], "resolve")

    def test_concurrent_review(self):
        key = self.batch()

        def attempt(name):
            try:
                self.store.review(
                    key, "INV-103", 0, "resolve", name, "Evidence checked"
                )
            except Conflict:
                return False
            return True

        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(attempt, ["A", "B"])), 1)
        self.store.review(
            key, "INV-103", 1, "reopen", "lead", "Additional evidence arrived"
        )
        self.assertEqual(len(self.store.detail(key)["audit"]), 3)

    def test_parallel_import(self):
        with ThreadPoolExecutor(4) as pool:
            results = list(
                pool.map(
                    lambda _: self.store.import_batch(self.orders, self.bank), range(8)
                )
            )
        self.assertEqual(sum(created for _, created in results), 1)
