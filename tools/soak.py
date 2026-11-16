"""Sustained offline checks for concurrent snapshot reads and atomic report updates."""
import argparse
import json
import os
import random
import sqlite3
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from network_sql.adapters.solarwinds import import_orion
from network_sql.database import seed
from network_sql.evaluation_io import load_report, write_report
from network_sql.executor import execute_query
from network_sql.source import validate_schema

FIXTURES = Path(__file__).resolve().parents[1] / 'network_sql' / 'fixtures'


def run(duration, workers=4, operational=False):
    deadline = time.monotonic() + duration
    counters = {'queries':0,'report_reads':0,'report_writes':0,'demo_preparations':0,'operational_queries':0}
    lock = threading.Lock()
    with tempfile.TemporaryDirectory(prefix='network-sql-soak-') as directory:
        root = Path(directory)
        demo, snapshot, report_path = root/'demo.db', root/'orion.db', root/'report.json'
        seed(demo)
        if operational:
            from network_sql.operations_demo import create_snapshot
            create_snapshot(snapshot)
        else:
            import_orion(FIXTURES/'orion_nodes_simulated.json',FIXTURES/'orion_history_simulated.json',snapshot,simulated=True)
        original = snapshot.read_bytes()
        report = {'total':1,'passed':1,'accuracy':1.0,'results':[{'question':'Count devices','status':'pass'}]}
        write_report(report_path,report)
        def reader(index):
            rng = random.Random(index)
            while time.monotonic()<deadline:
                path, expected = (snapshot,8 if operational else 3) if rng.randrange(2) else (demo,6)
                validate_schema(path)
                actual = execute_query(path,'SELECT COUNT(*) FROM devices')['rows'][0][0]
                if actual != expected:
                    raise AssertionError(f'Wrong inventory count: {actual}, expected {expected}')
                if operational and path==snapshot:
                    from network_sql.operations_reporting import alert_summary,quality_summary
                    alerts=alert_summary(path);quality=quality_summary(path)
                    if (alerts['open_alerts'],alerts['unacknowledged'],quality['records'],quality['response_records'])!=(3,2,1171,1169):
                        raise AssertionError('Operational lifecycle or missing-response counts changed')
                    with lock: counters['operational_queries']+=2
                loaded = load_report(report_path)
                if loaded['passed'] != 1:
                    raise AssertionError('A partial or inconsistent report was observed')
                with lock:
                    counters['queries']+=1
                    counters['report_reads']+=1
                time.sleep(0.15)
        def writer():
            while time.monotonic()<deadline:
                write_report(report_path,report)
                # Demo setup is invoked on UI reruns; exercise it while readers query.
                seed(demo)
                with lock:
                    counters['report_writes']+=1
                    counters['demo_preparations']+=1
                time.sleep(0.5)
        with ThreadPoolExecutor(max_workers=workers+1) as executor:
            futures=[executor.submit(reader,index) for index in range(workers)]
            futures.append(executor.submit(writer))
            for future in futures:
                future.result()
        if snapshot.read_bytes()!=original:
            raise AssertionError('Read-only Orion snapshot changed during the soak test')
    return {'status':'passed','duration_seconds':duration,'workers':workers,'operational':operational,**counters,
            'scope':'Concurrent service reads, demo setup, and atomic report publishing; no model calls or live Orion access.'}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--duration',type=int,default=60)
    parser.add_argument('--workers',type=int,default=4)
    parser.add_argument('--report',type=Path,default=Path('data/soak-report.json'))
    parser.add_argument('--operational',action='store_true',help='Also verify operational alert and network-quality summaries')
    args=parser.parse_args()
    if not 1<=args.duration<=3600 or not 1<=args.workers<=8:
        parser.error('Use 1–3600 seconds and 1–8 reader workers.')
    result=run(args.duration,args.workers,args.operational)
    args.report.parent.mkdir(parents=True,exist_ok=True)
    args.report.write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result),flush=True)


if __name__=='__main__':
    main()
