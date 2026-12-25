"""Read-only analytics and human-review suggestions. Never mutate ledger evidence."""
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from datetime import date
from difflib import SequenceMatcher
import re

OUTCOMES = ("matched", "underpaid", "overpaid", "missing", "orphan")
def severity(score):
    return "critical" if score >= 85 else "high" if score >= 65 else "medium" if score >= 35 else "low"

def metrics(batch):
    rows = batch["items"]
    counts = Counter(i["outcome"] for i in rows)
    review = Counter(i["review"] for i in rows)
    amount = {k: sum(abs(i["delta"]) for i in rows if i["outcome"] == k) for k in OUTCOMES}
    cases = review["open"] + review["resolved"]
    return dict(
        net_difference=batch["received"] - batch["expected"],
        amounts=amount, counts={k: counts[k] for k in OUTCOMES},
        open_cases=review["open"], resolved_cases=review["resolved"],
        total_cases=cases, clear_cases=review["clear"],
        duplicate_cases=sum(bool(i["duplicate"]) for i in rows),
        duplicate_rows=None if batch["unique_settlements"] is None else batch["settlement_count"] - batch["unique_settlements"],
        duplicate_amount=None if batch["raw_received"] is None else batch["raw_received"] - batch["received"],
        split_orders=sum(len(i["ids"]) > 1 and i["outcome"] != "orphan" for i in rows),
        reconciliation_rate=round(100*counts["matched"]/batch["order_count"], 2) if batch["order_count"] else None,
        resolution_rate=round(100*review["resolved"]/cases, 2) if cases else None
    )

def profile(batch):
    rows = batch["items"]
    amounts = sorted(max(i["expected"], i["received"]) for i in rows)
    q1, q3 = (amounts[(len(amounts)-1)//4], amounts[3*(len(amounts)-1)//4]) if amounts else (0,0)
    limit = q3 + 3 * (q3-q1) // 2
    for i in rows:
        causes = []
        points = 0
        def add(score, reason):
            nonlocal points
            points += score
            causes.append(f"+{score}: {reason}")
        outcome = i["outcome"]
        if outcome != "matched":
            add({"missing":50,"orphan":45,"underpaid":30,"overpaid":30}[outcome], outcome + " settlement")
        if i["duplicate"]:
            add(45, "repeated settlement ID")
        if i["delta"]:
            basis = max(i["expected"], i["received"], 1)
            if abs(i["delta"])*100 >= basis*25:
                add(20, "difference at least 25% of larger amount")
            elif abs(i["delta"])*100 >= basis*5:
                add(10, "difference at least 5% of larger amount")
            if len(amounts) >= 8 and abs(i["delta"]) > limit:
                add(20, "difference exceeds batch IQR amount fence")
        i["risk_score"] = min(100, points)
        i["risk_reasons"] = causes or ["No rule triggered"]
        i["severity"] = severity(i["risk_score"])
        i["effective_priority"] = i["severity"] if i["priority"] == "auto" else i["priority"]
        i["within_tolerance"] = outcome in ("underpaid","overpaid") and abs(i["delta"]) <= batch["tolerance"]
        i["split"] = len(i["ids"]) > 1
        i["statistical_outlier"] = len(amounts)>=8 and max(i["expected"], i["received"]) > limit
    return batch

def normalized(ref):
    return re.sub(r"[^a-z0-9]", "", ref.lower())

def suggestions(batch, sources):
    """Bounded candidate lookup by amount or normalized reference. No auto-linking."""
    orders, bank = sources
    order_dates = {r["reference"]: r.get("date") for r in orders}
    bank_dates = defaultdict(set)
    for r in bank:
        if r.get("date"):
            bank_dates[r["reference"]].add(r["date"])
    orphan = sorted((i["received"], i["reference"]) for i in batch["items"] if i["outcome"] == "orphan")
    amounts = [a for a,_ in orphan]
    by_normal = defaultdict(list)
    for a,ref in orphan:
        by_normal[normalized(ref)].append((a,ref))
    missing = [i for i in batch["items"] if i["outcome"] == "missing"]
    result = []
    tol, window = batch["tolerance"], batch["date_window"]
    for i in missing[:10000]:
        ref, expected = i["reference"], i["expected"]
        lo, hi = bisect_left(amounts, expected-tol), bisect_right(amounts, expected+tol)
        # Bound ambiguous candidates; show no speculative auto-match.
        candidates = set(orphan[lo:min(hi,lo+60)]) | set(by_normal.get(normalized(ref),[])[:60])
        for received, other in sorted(candidates):
            if abs(received-expected) > tol:
                continue
            same_norm = normalized(ref)==normalized(other)
            similarity = SequenceMatcher(None, normalized(ref), normalized(other), autojunk=False).ratio()
            if similarity < .6 and not same_norm:
                continue
            days = None
            if order_dates.get(ref) and bank_dates[other]:
                days = min(abs((date.fromisoformat(order_dates[ref])-date.fromisoformat(d)).days) for d in bank_dates[other])
                if days > window:
                    continue
            confidence = round(60*similarity + (30 if received==expected else 20) + (10 if days is not None else 0))
            if hi-lo > 60:
                confidence = min(confidence, 70)
            result.append(dict(order=ref, deposit=other, expected=expected, received=received,
                               delta=received-expected, confidence=confidence, date_gap=days,
                               evidence=("normalized reference" if same_norm else f"reference similarity {similarity:.0%}")+
                               ("; exact amount" if expected==received else "; within tolerance")+
                               (f"; date gap {days} days" if days is not None else "; date not available")))
        if len(result) >= 2000:
            break
    return sorted(result,key=lambda x:(-x["confidence"],x["order"],x["deposit"]))[:200]

def enrich(batch):
    batch["metrics"] = metrics(batch)
    return profile(batch)

def money(v,currency):
    sign = "-" if v<0 else ""
    a,b = divmod(abs(v),100)
    return f"{sign}{currency} {a:,}.{b:02d}"

def answer(batch, question, store):
    q = question.lower().strip()
    m = batch["metrics"]
    f = lambda n: money(n,batch["currency"])
    def listing(rows):
        return "\n".join(f"{r['reference']}: {r['outcome']}, delta {f(r['delta'])}, risk {r['risk_score']}/100, {r['review']}" for r in rows[:15]) or "None in this batch."
    # Exact reference match; longest first to avoid matching prefixes.
    tokens = set(re.findall(r"[a-z0-9][a-z0-9._/-]*",q))
    chosen = next((i for i in batch["items"] if i["reference"].lower() in tokens),None)
    if chosen:
        i=chosen
        return f"{i['reference']}: expected {f(i['expected'])}, received {f(i['received'])}, delta {f(i['delta'])}. Finding: {i['outcome']}. Review: {i['review']}. Risk {i['risk_score']}/100. "+ "; ".join(i["risk_reasons"]) + ". Settlement IDs: " + (", ".join(i["ids"][:20]) or "none")
    if any(k in q for k in ("gross","net","difference","discrepancy","discrepancies")):
        return f"Net difference = received minus expected = {f(m['net_difference'])}. Gross discrepancy = sum of absolute row differences = {f(batch['gross_difference'])}. Shortfalls and excess payments can cancel in the net, not in gross. Resolving a case does not change either total."
    for words, outcome in [(("missing",),"missing"),(("underpaid","underpayment","shortfall"),"underpaid"),(("overpaid","overpayment"),"overpaid"),(("orphan","unmatched","extra deposit"),"orphan")]:
        if any(k in q for k in words):
            rows = [i for i in batch["items"] if i["outcome"]==outcome]
            return f"{len(rows)} {outcome} references; total difference {f(m['amounts'][outcome])}. Showing up to 15:\n"+listing(rows)
    if "duplicate" in q:
        return f"{m['duplicate_cases']} flagged references; repeated identical rows are excluded from received totals.\n"+listing([i for i in batch["items"] if i["duplicate"]])
    if any(k in q for k in ("risk","urgent","priority","review")):
        rows=sorted((i for i in batch["items"] if i["review"]=="open"),key=lambda i:-i["risk_score"])
        return f"{len(rows)} open cases, sorted by rule-based risk. Showing up to 15:\n"+listing(rows)
    if any(k in q for k in ("summary","summarize","overview","batch","total","rate")):
        return f"Batch has {batch['order_count']} orders and {batch['settlement_count']} bank rows. Expected {f(batch['expected'])}, received {f(batch['received'])}, net {f(m['net_difference'])}, gross {f(batch['gross_difference'])}. {m['open_cases']} open, {m['resolved_cases']} resolved. Matched-order rate: {m['reconciliation_rate']}%." 
    return "I can answer batch summaries, net/gross differences, missing/underpaid/overpaid payments, duplicates, unmatched deposits, urgent cases, or explain a specific reference. This local assistant only uses the selected batch; it cannot invent or modify transactions."

def machine_anomalies(batch):
    """Optional, unsupervised exploratory model; not a fraud probability."""
    rows=batch["items"]
    if len(rows)<30:
        return {"available":False,"message":"Isolation Forest requires at least 30 references. Rule scores and IQR flags remain available."}
    try:
        from sklearn.ensemble import IsolationForest
    except ImportError:
        return {"available":False,"message":"Optional dependency unavailable: pip install -r requirements-ml.txt"}
    features=[[i["expected"]/100,i["received"]/100,abs(i["delta"])/max(1,i["expected"],i["received"]),len(i["ids"]),int(i["duplicate"])] for i in rows]
    model=IsolationForest(n_estimators=100,contamination="auto",random_state=42,n_jobs=1)
    model.fit(features)
    scores=model.decision_function(features)
    ranked=sorted(zip(rows,scores),key=lambda x:x[1])
    return {"available":True,"message":"Unsupervised Isolation Forest, fitted to current batch. Lower score = more unusual, not a fraud probability. Showing up to 50 flagged references.",
            "items":[{"reference":i["reference"],"score":round(float(s),5),"outcome":i["outcome"]} for i,s in ranked if s<0][:50],
            "flagged":int(sum(s<0 for s in scores))}
