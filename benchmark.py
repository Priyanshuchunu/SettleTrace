"""Reproduce parsing, reconciliation, source retention and commit on fresh DBs."""
import argparse
import json
import platform
import statistics
import tempfile
import time
from pathlib import Path
from settle import Store

def measure(n,trials):
    orders="reference,currency,amount\n"+"".join(f"R-{i},INR,100\n" for i in range(n))
    bank="settlement_id,reference,currency,amount\n"+"".join(f"P-{i},R-{i},INR,{99 if i%100==0 else 100}\n" for i in range(n))
    timings=[]
    with tempfile.TemporaryDirectory() as tmp:
        for i in range(trials):
            store=Store(Path(tmp)/f"{i}.db")
            start=time.perf_counter()
            key,_=store.import_batch(orders,bank)
            timings.append(round(time.perf_counter()-start,4))
            detail=store.detail(key)
            assert sum(r["review"]=="open" for r in detail["items"])==(n+99)//100
            assert detail["gross_difference"]==100*((n+99)//100)
    return dict(orders=n,settlements=n,trials_seconds=timings,median_seconds=statistics.median(timings),verified_open_cases=(n+99)//100)

def main():
    p=argparse.ArgumentParser();p.add_argument("--sizes",nargs="+",type=int,default=[10000,100000]);p.add_argument("--trials",type=int,default=5);args=p.parse_args()
    print(json.dumps(dict(python=platform.python_version(),platform=platform.platform(),processor=platform.processor(),scope="parse, reconcile, retain normalized sources, commit; excludes network/UI and detail read",workloads=[measure(n,args.trials) for n in args.sizes]),indent=2))
if __name__=="__main__":main()
