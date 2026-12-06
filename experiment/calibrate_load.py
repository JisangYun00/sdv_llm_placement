"""Vehicle-only load calibration; no model inference or network changes."""
import argparse
import time
import math
from pathlib import Path
from experiment import runner, research
from analysis.research_report import rows, resource_metrics, table, write_csv
from core import metrics


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--rates',type=int,nargs='+',default=[100,500,1000,2000]);p.add_argument('--workers',type=int,default=8)
    p.add_argument('--iterations',type=int,default=1000);p.add_argument('--seconds',type=int,default=12)
    a=p.parse_args()
    if not (1<=a.workers<=12 and 5<=a.seconds<=60 and 1<=a.iterations<=10000 and all(0<x<=5000 for x in a.rates)):p.error('invalid calibration bounds')
    import fcntl
    lockpath=Path('results/.research-live.lock');lockpath.parent.mkdir(exist_ok=True)
    with lockpath.open('a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        c=research.load('configs/experiment.json');c.update(local_model='qwen3:4b',period_ms=20,vehicle_deadline_ms=20,vehicle_iterations=1000,background_iterations=a.iterations,background_workers=a.workers,monitor_interval_s=.2)
        research.residency(c,False)
        out=Path('results/calibration')/str(time.time_ns());out.mkdir(parents=True); result=[]
        for rate in [0]+sorted(set(a.rates)):
            folder=out/str(rate);folder.mkdir();c['background_rate']={'low':0,'high':rate}
            start=time.monotonic_ns()+int(2e9);end=start+int(a.seconds*1e9)
            procs=runner._start_background(c,'high',start,end,folder,False)
            try:
                time.sleep(max(0,(end-time.monotonic_ns())/1e9))
            finally:
                for proc in procs:proc.join(timeout=3)
                for proc in procs:
                    if proc.is_alive():proc.terminate();proc.join(timeout=3)
            if any(proc.exitcode!=0 for proc in procs):raise RuntimeError('calibration process failed')
            v=metrics.vehicle(rows(folder/'periodic.jsonl'),math.ceil(a.seconds*1000/20))
            b=metrics.background([r for f in folder.glob('background_*.jsonl') for r in rows(f)],a.seconds)
            res=resource_metrics(rows(folder/'resources.jsonl'),rows(folder/'tegrastats.jsonl'),dict(start_ns=start,end_ns=end),0)
            row=dict(rate=rate,workers=a.workers,iterations=a.iterations,cpu=res.get('cpu_busy_pct_mean'),p99=v.get('response_p99_ms'),miss=v.get('deadline_miss_pct'),throughput=b.get('background_jobs_per_s'));result.append(row)
            table(out/'calibration.txt','Vehicle-only calibration; candidate rates, not final settings',result,[(k,k) for k in row],'No LLM calls');write_csv(out/'calibration.csv',result);print(row,flush=True)
            if row['miss'] is None or row['miss']>1:break
        print('Calibration: '+str(out))
if __name__=='__main__':main()
