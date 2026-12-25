"""SettleTrace HTTP service. Local by default; use a TLS reverse proxy for deployment."""
import argparse
import csv
import getpass
import json
import logging
import os
import re
import threading
import time
from collections import defaultdict
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs
from settle import Store, Conflict
from security import Auth
from intelligence import enrich, suggestions, answer, machine_anomalies
from reports import csv_report, pdf_report

ROOT=Path(__file__).resolve().parent
LOG=logging.getLogger("settletrace")
DEMO_USERS=(("admin","SettleTraceDemo123","admin"),("analyst","SettleTraceDemo123","analyst"),("reviewer","SettleTraceDemo123","reviewer"))

def json_safe(v):
    """Serialize large integers exactly; browser uses BigInt for monetary formatting."""
    if isinstance(v,dict): return {k:json_safe(x) for k,x in v.items()}
    if isinstance(v,list): return [json_safe(x) for x in v]
    if type(v) is int and abs(v)>9007199254740991: return str(v)
    return v

def handler(store, auth=None, demo=False, secure_cookie=False):
    auth=auth or Auth(store)
    attempts=defaultdict(list)
    lock=threading.Lock()
    class API(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(60)
        def reply(self,status,value,mime="application/json",filename=None,cookie=None):
            data=json.dumps(json_safe(value),ensure_ascii=False).encode("utf-8") if mime=="application/json" else value.encode("utf-8") if isinstance(value,str) else value
            self.send_response(status)
            self.send_header("Content-Type",mime)
            self.send_header("Content-Length",str(len(data)))
            self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("X-Frame-Options","DENY")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
            if filename: self.send_header("Content-Disposition",f'attachment; filename="{filename}"')
            if cookie: self.send_header("Set-Cookie",cookie)
            self.end_headers()
            self.wfile.write(data)
        def token(self):
            try:
                cookies=SimpleCookie(self.headers.get("Cookie",""))
                return cookies["st_session"].value if "st_session" in cookies else None
            except Exception: return None
        def authorized(self,roles=None):
            user=auth.session(self.token())
            if not user:
                self.reply(401,{"error":"Sign in to continue"}); return None
            if roles and user["role"] not in roles:
                self.reply(403,{"error":"Your role cannot perform this action"}); return None
            return user
        def good_host(self):
            host=self.headers.get("Host","")
            # Protect local application against DNS rebinding; deployment can explicitly allow a proxy hostname.
            allowed=os.getenv("SETTLE_ALLOWED_HOSTS","localhost,127.0.0.1,[::1]").split(",")
            hostname=host.rsplit(":",1)[0] if re.search(r":\d+$",host) else host
            if hostname not in allowed:
                self.reply(403,{"error":"Host not allowed"}); return False
            return True
        def cookie(self,token,age):
            return f"st_session={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={age}"+("; Secure" if secure_cookie else "")
        def get_batch(self,key):
            if not re.fullmatch("[a-f0-9]{64}",key): raise KeyError(key)
            return enrich(store.detail(key))
        def do_GET(self):
            if not self.good_host(): return
            u=urlsplit(self.path); path=u.path
            try:
                static={"/":("index.html","text/html; charset=utf-8"),"/style.css":("style.css","text/css; charset=utf-8"),"/dashboard.js":("dashboard.js","text/javascript; charset=utf-8")}
                if path in static:
                    filename,mime=static[path]
                    return self.reply(200,(ROOT/filename).read_bytes(),mime)
                if path=="/api/session":
                    return self.reply(200,{"user":auth.session(self.token()),"demo":demo})
                if not self.authorized(): return
                if path=="/api/batches": return self.reply(200,store.batches())
                if path=="/api/history": return self.reply(200,store.history())
                if path=="/api/users":
                    return self.reply(200,[{"username":u["username"],"role":u["role"]} for u in auth.users()])
                if path.startswith("/api/batches/"):
                    parts=path.split("/")
                    if len(parts) not in (4,5): raise KeyError(path)
                    detail=self.get_batch(parts[3])
                    sub=parts[4] if len(parts)==5 else ""
                    if not sub: return self.reply(200,detail)
                    if sub=="suggestions": return self.reply(200,suggestions(detail,store.sources(detail["id"])))
                    if sub=="export":
                        filters={k:v[0] for k,v in parse_qs(u.query).items()}
                        return self.reply(200,csv_report(detail,filters),"text/csv; charset=utf-8","settlement-review.csv")
                    if sub=="audit": return self.reply(200,csv_report(detail,audit=True),"text/csv; charset=utf-8","settlement-audit.csv")
                    if sub=="report": return self.reply(200,pdf_report(detail),"application/pdf","settlement-report.pdf")
                self.reply(404,{"error":"Unknown resource"})
            except KeyError: self.reply(404,{"error":"Unknown batch or resource"})
            except (BrokenPipeError,ConnectionResetError): pass
            except Exception:
                LOG.exception("GET failed")
                self.reply(500,{"error":"Unexpected service error; see server log"})
        def do_POST(self):
            if not self.good_host(): return
            try:
                if self.headers.get_content_type()!="application/json": return self.reply(415,{"error":"Send JSON"})
                origin=self.headers.get("Origin")
                scheme="https" if secure_cookie else "http"
                if origin and origin!=scheme+"://"+self.headers.get("Host",""): return self.reply(403,{"error":"Origin mismatch"})
                size=int(self.headers.get("Content-Length","0"))
                if not 0<size<=64*1024*1024: raise ValueError("Request limit: 64 MiB")
                b=json.loads(self.rfile.read(size))
                if not isinstance(b,dict): raise ValueError("Expected JSON object")
                path=urlsplit(self.path).path
                if path=="/api/login":
                    ip=self.client_address[0]
                    with lock:
                        attempts[ip]=[t for t in attempts[ip] if time.monotonic()-t<60]
                        if len(attempts[ip])>=10: return self.reply(429,{"error":"Too many login attempts; wait one minute"})
                        attempts[ip].append(time.monotonic())
                    token=auth.login(b.get("username"),b.get("password"))
                    if not token: return self.reply(401,{"error":"Incorrect username or password"})
                    with lock: attempts.pop(ip,None)
                    auth.logout(self.token())
                    return self.reply(200,{"user":auth.session(token)},cookie=self.cookie(token,28800))
                user=self.authorized()
                if not user: return
                role,user_name=user["role"],user["username"]
                if path=="/api/logout":
                    auth.logout(self.token())
                    return self.reply(200,{"ok":True},cookie=self.cookie("",0))
                if path=="/api/password":
                    auth.change_password(user_name,b.get("current"),b.get("new"))
                    return self.reply(200,{"ok":True},cookie=self.cookie("",0))
                if path=="/api/users":
                    if role!="admin": return self.reply(403,{"error":"Admin required"})
                    auth.create(b.get("username"),b.get("password"),b.get("role"))
                    return self.reply(201,{"ok":True})
                if path in ("/api/import","/api/sample","/api/configure"):
                    if role not in ("admin","analyst"): return self.reply(403,{"error":"Analyst or admin required"})
                    if path=="/api/configure":
                        store.configure(b["batch"],b["tolerance"],b["date_window"],user_name)
                        return self.reply(200,{"saved":True})
                    if path=="/api/sample":
                        sample=b.get("sample","classic")
                        if sample not in ("classic","advanced","ml"): raise ValueError("Unknown sample")
                        suffix={"classic":"","advanced":"_advanced","ml":"_ml"}[sample]
                        names=(f"orders{suffix}.csv",f"bank{suffix}.csv")
                        order,bank=[(ROOT/"examples"/name).read_text(encoding="utf-8") for name in names]
                    else:
                        order,bank=b.get("orders"),b.get("bank")
                        if not all(isinstance(s,str) for s in (order,bank)): raise ValueError("Both CSVs required")
                    key,new=store.import_batch(order,bank,user_name)
                    return self.reply(201 if new else 200,dict(id=key,created=new))
                if path in ("/api/review","/api/investigate"):
                    if role not in ("admin","reviewer"): return self.reply(403,{"error":"Reviewer or admin required"})
                    if not all(isinstance(b.get(k),str) for k in ("batch","reference")): raise ValueError("Invalid case")
                    if path=="/api/review":
                        store.review(b["batch"],b["reference"],b.get("version"),b.get("action"),user_name,b.get("note"),b.get("reason",""))
                    else:
                        store.update_case(b["batch"],b["reference"],b.get("version"),b.get("assignee"),b.get("priority"),user_name,b.get("note"),b.get("reason",""))
                    return self.reply(200,{"saved":True})
                if path=="/api/ask":
                    q=b.get("question")
                    if not isinstance(q,str) or not 1<=len(q.strip())<=400: raise ValueError("Enter a 1–400 character question")
                    return self.reply(200,{"answer":answer(self.get_batch(b["batch"]),q,store)})
                if path=="/api/anomalies":
                    return self.reply(200,machine_anomalies(self.get_batch(b["batch"])))
                self.reply(404,{"error":"Unknown route"})
            except Conflict as e: self.reply(409,{"error":str(e)})
            except KeyError: self.reply(400,{"error":"Missing field or batch not found"})
            except (ValueError,csv.Error,TypeError) as e: self.reply(400,{"error":str(e)})
            except (BrokenPipeError,ConnectionResetError): pass
            except Exception:
                LOG.exception("POST failed")
                self.reply(500,{"error":"Unexpected service error; see server log"})
    return API

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--port",type=int,default=8086)
    parser.add_argument("--host",default="127.0.0.1")
    parser.add_argument("--db")
    parser.add_argument("--open-browser",action="store_true")
    parser.add_argument("--demo",action="store_true",help="Local synthetic demo accounts/database")
    parser.add_argument("--secure-cookie",action="store_true",help="Use behind HTTPS reverse proxy")
    args=parser.parse_args()
    logging.basicConfig(level=logging.INFO,format="%(asctime)s %(levelname)s %(message)s")
    if args.demo and args.host not in ("127.0.0.1","localhost"):
        parser.error("Demo accounts must stay on loopback")
    if args.demo and args.db:
        parser.error("Demo uses a separate data/demo.db; omit --db")
    store=Store(args.db or ROOT/"data"/("demo.db" if args.demo else "ledger.db"))
    auth=Auth(store)
    if args.demo:
        existing={u["username"] for u in auth.users()}
        for name,password,role in DEMO_USERS:
            if name not in existing: auth.create(name,password,role)
        print("Demo login: admin / SettleTraceDemo123 (synthetic/local use only)")
    elif not auth.users():
        username=os.getenv("SETTLE_ADMIN_USER","admin")
        password=os.getenv("SETTLE_ADMIN_PASSWORD") or getpass.getpass("Create admin password (12+ characters): ")
        auth.create(username,password,"admin")
        print("Admin account created:",username)
    http=ThreadingHTTPServer((args.host,args.port),handler(store,auth,args.demo,args.secure_cookie))
    url=f"http://{args.host}:{http.server_port}/"
    print(f"Open {url}",flush=True)
    if args.open_browser:
        import webbrowser
        webbrowser.open(url)
    try: http.serve_forever()
    except KeyboardInterrupt: pass
    finally: http.server_close()

if __name__=="__main__": main()
