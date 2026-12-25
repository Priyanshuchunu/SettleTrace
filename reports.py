"""CSV and portable dependency-free PDF report generation."""
import csv
import io
from intelligence import money

def safe_cell(value):
    if isinstance(value,str) and value.lstrip().startswith(("=","+","-","@","\t","\r")):
        return "'" + value
    return value

def export_rows(batch, filters):
    q=filters.get("q","").lower()
    result=[]
    for i in batch["items"]:
        if q and not any(q in x.lower() for x in [i["reference"],*i["ids"],i["assignee"]]): continue
        if filters.get("cases")=="1" and i["review"]=="clear": continue
        if filters.get("review") and i["review"]!=filters["review"]: continue
        if filters.get("outcome") and ("duplicate" if i["duplicate"] and filters["outcome"]=="duplicate" else i["outcome"])!=filters["outcome"]: continue
        if filters.get("severity") and i["severity"]!=filters["severity"]: continue
        result.append(i)
    return result

def csv_report(batch,filters=None,audit=False):
    sio=io.StringIO(newline="")
    w=csv.writer(sio)
    if audit:
        fields=["at","reference","action","reviewer","note"]
        w.writerow(fields)
        for a in batch["audit"]: w.writerow([safe_cell(a[k] or "") for k in fields])
    else:
        fields=["reference","expected","received","delta","outcome","duplicate","review","risk_score","severity","assignee","effective_priority","ids","within_tolerance"]
        w.writerow(["currency"]+[x+"_minor" if x in ("expected","received","delta") else x for x in fields])
        for i in export_rows(batch,filters or {}):
            w.writerow([batch["currency"]]+[safe_cell(";".join(i[x]) if isinstance(i[x],list) else i[x]) for x in fields])
    return sio.getvalue()

def pdf_report(batch):
    """A standards-compatible paginated PDF, with embedded base Helvetica fonts."""
    import textwrap
    m=batch["metrics"]
    f=lambda v: money(v,batch["currency"]) if v is not None else "Not retained (legacy batch)"
    lines=[
        ("SettleTrace | Reconciliation report", 19),
        ("Batch: "+batch["id"][:20]+" | "+batch["created"][:19]+" UTC", 10),
        ("Financial summary (currency: "+batch["currency"]+")",14),
        ("Expected: "+f(batch["expected"])+"     Received (deduplicated): "+f(batch["received"]),11),
        ("Raw received: "+f(batch["raw_received"]),11),
        ("Net difference: "+f(m["net_difference"])+"     Gross discrepancy: "+f(batch["gross_difference"]),11),
        (f"Orders: {batch['order_count']} | Bank rows: {batch['settlement_count']} | Duplicate rows: {m['duplicate_rows']}",10),
        (f"Open: {m['open_cases']} | Resolved: {m['resolved_cases']} | Matched orders: {m['counts']['matched']}",10),
        ("Discrepancies",14)]
    for k in ("missing","underpaid","overpaid","orphan"):
        lines.append((f"{k.title()}: {m['counts'][k]} references | {f(m['amounts'][k])}",11))
    lines.extend([("Risk-ranked review cases (first 100; export CSV for complete ledger)",13),
                  ("Risk score is rule-based, not fraud probability. Review status does not alter amounts.",9)])
    rows=sorted((i for i in batch["items"] if i["review"]!="clear"),key=lambda i:(i["review"]!="open",-i["risk_score"],i["reference"]))
    for i in rows[:100]:
        for line in textwrap.wrap(f"{i['reference']} | {i['outcome']} | {f(i['delta'])} | risk {i['risk_score']}/100 | {i['review']} | assigned: {i['assignee'] or '-'}",95):
            lines.append((line,9))
    if not rows: lines.append(("No review cases in this batch.",11))
    pages=[]; current=[]; y=760
    for line,size in lines:
        height=size+9
        if y-height<55:
            pages.append(current); current=[]; y=760
        current.append((line,size,y)); y-=height
    pages.append(current)
    objects=[b"<< /Type /Catalog /Pages 2 0 R >>",b"",b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    pids=[]
    def escaped(s):
        return s.encode("latin-1","replace").decode("latin-1").replace("\\","\\\\").replace("(","\\(").replace(")","\\)")
    for n,page in enumerate(pages,1):
        cmds=["0.12 0.23 0.29 rg"]
        for line,size,y in page:
            cmds.append(f"BT /F1 {size} Tf 48 {y} Td ({escaped(line)}) Tj ET")
        cmds.append(f"BT /F1 9 Tf 48 28 Td (SettleTrace 2.0  |  Page {n} of {len(pages)}) Tj ET")
        stream="\n".join(cmds).encode("latin-1")
        cid=len(objects)+1; objects.append(b"<< /Length "+str(len(stream)).encode()+b" >>\nstream\n"+stream+b"\nendstream")
        pid=len(objects)+1; pids.append(pid)
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 3 0 R >> >> /Contents {cid} 0 R >>".encode())
    objects[1]=f"<< /Type /Pages /Count {len(pids)} /Kids [{' '.join(f'{p} 0 R' for p in pids)}] >>".encode()
    out=bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"); offsets=[0]
    for n,obj in enumerate(objects,1):
        offsets.append(len(out)); out+=f"{n} 0 obj\n".encode()+obj+b"\nendobj\n"
    xref=len(out); out+=f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode()
    for offset in offsets[1:]: out+=f"{offset:010d} 00000 n \n".encode()
    out+=f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    return bytes(out)
