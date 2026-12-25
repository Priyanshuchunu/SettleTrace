import csv
import io
import importlib.util
import json
import tempfile
import threading
import unittest
from pathlib import Path
from http.cookiejar import CookieJar
from http.server import ThreadingHTTPServer
from urllib.request import build_opener, HTTPCookieProcessor, Request
from urllib.error import HTTPError
from settle import Store, Conflict
from intelligence import enrich, suggestions, answer, machine_anomalies
from security import Auth
from reports import csv_report,pdf_report
from app import handler

ROOT=Path(__file__).parent
class UpgradeTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        self.store=Store(Path(tmp.name)/"ledger.db")
    def sample(self,advanced=False):
        suffix="_advanced" if advanced else ""
        return self.store.import_batch(*[(ROOT/"examples"/f"{name}{suffix}.csv").read_text() for name in ("orders","bank")])[0]
    def test_metrics(self):
        b=enrich(self.store.detail(self.sample()));m=b["metrics"]
        self.assertEqual(b["expected"],306549);self.assertEqual(b["received"],306549)
        self.assertEqual(m["net_difference"],0);self.assertEqual(b["gross_difference"],25100)
        self.assertEqual(b["raw_received"],316548);self.assertEqual(m["duplicate_rows"],1)
        self.assertEqual(m["duplicate_amount"],9999);self.assertEqual(m["open_cases"],5)
        self.assertEqual(m["amounts"],dict(matched=0,underpaid=5000,overpaid=5000,missing=7550,orphan=7550))
    def test_review_keeps_balance(self):
        key=self.sample();b=enrich(self.store.detail(key))
        self.store.review(key,"INV-103",0,"resolve","reviewer","Evidence reviewed","Evidence verified")
        after=enrich(self.store.detail(key))
        self.assertEqual(b["gross_difference"],after["gross_difference"]);self.assertEqual(after["metrics"]["open_cases"],4)
        self.assertEqual(after["metrics"]["resolved_cases"],1)
    def test_suggestions_and_date_policy(self):
        key=self.sample(True);b=enrich(self.store.detail(key))
        rows=suggestions(b,self.store.sources(key))
        self.assertTrue(any(i["order"]=="INV-412" and i["deposit"]=="INV412" for i in rows))
        self.store.configure(key,0,0,"analyst")
        self.assertFalse(any(i["order"]=="INV-412" and i["deposit"]=="INV412" for i in suggestions(enrich(self.store.detail(key)),self.store.sources(key))))
        self.assertEqual(self.store.detail(key)["gross_difference"],b["gross_difference"])
    def test_configurable_tolerance(self):
        key=self.sample();self.store.configure(key,5000,3,"analyst")
        b=enrich(self.store.detail(key));i=next(i for i in b["items"] if i["reference"]=="INV-103")
        self.assertTrue(i["within_tolerance"]);self.assertEqual(i["review"],"open");self.assertEqual(i["delta"],-5000)
    def test_assignment_concurrency(self):
        auth=Auth(self.store);auth.create("reviewer","StrongPass1234","reviewer")
        key=self.sample()
        self.store.update_case(key,"INV-103",0,"reviewer","critical","admin","Follow up with bank")
        with self.assertRaises(Conflict):self.store.review(key,"INV-103",0,"resolve","reviewer","Stale revision")
        b=self.store.detail(key);i=next(i for i in b["items"] if i["reference"]=="INV-103")
        self.assertEqual(i["assignee"],"reviewer");self.assertEqual(i["version"],1);self.assertEqual(i["priority"],"critical")
    def test_risk_explanations(self):
        b=enrich(self.store.detail(self.sample()));i=next(i for i in b["items"] if i["reference"]=="INV-106")
        self.assertEqual(i["risk_score"],45);self.assertIn("repeated settlement ID",i["risk_reasons"][0])
        self.assertTrue(all(0<=i["risk_score"]<=100 for i in b["items"]))
    def test_assistant_and_reports(self):
        b=enrich(self.store.detail(self.sample()))
        self.assertIn("INR 0.00",answer(b,"why is net different from gross",self.store))
        self.assertIn("INV-105",answer(b,"which payments are missing",self.store))
        self.assertIn("INR 50.00",answer(b,"INV-103",self.store))
        rows=list(csv.DictReader(io.StringIO(csv_report(b,{"cases":"1"}))))
        self.assertEqual(len(rows),5);self.assertTrue(all(r["review"]!="clear" for r in rows))
        self.assertEqual(len(list(csv.DictReader(io.StringIO(csv_report(b,{"outcome":"duplicate"}))))),1)
        self.assertTrue(pdf_report(b).startswith(b"%PDF-1.4"))
        self.assertFalse(machine_anomalies(b)["available"])
    @unittest.skipUnless(importlib.util.find_spec("sklearn"),"Optional scikit-learn dependency not installed")
    def test_optional_ml(self):
        key=self.store.import_batch(*[(ROOT/"examples"/f"{name}_ml.csv").read_text() for name in ("orders","bank")])[0]
        report=machine_anomalies(enrich(self.store.detail(key)))
        self.assertTrue(report["available"])
        self.assertGreater(report["flagged"],0)
        self.assertTrue(all(row["score"]<0 for row in report["items"]))
    def test_invalid_date(self):
        with self.assertRaises(ValueError): self.store.import_batch("reference,currency,amount,date\nR1,INR,1,2026-02-31\n","settlement_id,reference,currency,amount\n")
    def test_auth(self):
        a=Auth(self.store);a.create("alice","StrongPass1234","admin")
        self.assertIsNone(a.login("alice","wrong"))
        token=a.login("alice","StrongPass1234");self.assertEqual(a.session(token)["role"],"admin")
        a.change_password("alice","StrongPass1234","AnotherStrong123")
        self.assertIsNone(a.session(token));self.assertIsNotNone(a.login("alice","AnotherStrong123"))
    def test_legacy_backfill(self):
        key=self.sample()
        with self.store.connection(True) as c: c.execute("DELETE FROM sources")
        self.assertIsNone(self.store.detail(key)["raw_received"])
        self.assertEqual(self.sample(),key);self.assertEqual(self.store.detail(key)["raw_received"],316548)
    def test_csv_injection(self):
        a=Auth(self.store);a.create("reviewer","StrongPass1234","reviewer")
        key=self.sample();self.store.review(key,"INV-103",0,"resolve","reviewer","=1+1")
        b=enrich(self.store.detail(key));self.assertIn("'=1+1",csv_report(b,audit=True))
    def test_http_permissions_and_exports(self):
        a=Auth(self.store)
        for name in ("admin","analyst","reviewer"):a.create(name,"StrongPass1234",name)
        server=ThreadingHTTPServer(("127.0.0.1",0),handler(self.store,a))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        base=f"http://127.0.0.1:{server.server_port}/api/"
        c=build_opener(HTTPCookieProcessor(CookieJar()))
        def req(path,payload=None,status=200):
            r=Request(base+path,data=None if payload is None else json.dumps(payload).encode(),headers={"Content-Type":"application/json"})
            try:
                with c.open(r) as x:
                    self.assertEqual(x.status,status)
                    return x.read()
            except HTTPError as x:
                self.assertEqual(x.code,status);return x.read()
        req("batches",status=401)
        req("login",{"username":"analyst","password":"StrongPass1234"})
        key=json.loads(req("sample",{},201))["id"]
        req("review",{"batch":key},403)
        imported=json.loads(req("import",{"orders":(ROOT/"examples/orders_advanced.csv").read_text(),"bank":(ROOT/"examples/bank_advanced.csv").read_text()},201))
        detail=json.loads(req("batches/"+imported["id"]))
        self.assertEqual(detail["order_count"],11)
        self.assertEqual(detail["audit"][0]["reviewer"],"analyst")
        self.assertTrue(json.loads(req("batches/"+imported["id"]+"/suggestions")))
        filtered=list(csv.DictReader(io.StringIO(req("batches/"+imported["id"]+"/export?q=INV-205").decode())))
        self.assertEqual(len(filtered),1)
        self.assertEqual(filtered[0]["reference"],"INV-205")
        req("users",{"username":"evil","role":"admin","password":"StrongPass1234"},403)
        req("logout",{})
        req("login",{"username":"reviewer","password":"StrongPass1234"})
        req("sample",{},403)
        req("review",{"batch":key,"reference":"INV-103","version":0,"action":"resolve","note":"Evidence reviewed"})
        self.assertTrue(req("batches/"+key+"/report").startswith(b"%PDF"))
        self.assertIn(b"INV-103",req("batches/"+key+"/export"))
if __name__=="__main__":unittest.main()
