"""Authored Orion-shaped alert and network-quality investigation snapshot."""
import argparse
import json
import tempfile
from datetime import datetime,timedelta,timezone
from pathlib import Path

from network_sql.adapters.solarwinds import normalize
from network_sql.import_snapshot import import_snapshot
from network_sql.week_demo import responses


def payload():
    nodes,cpu=responses()
    result=normalize(nodes,cpu)
    result['snapshot_context']=[{'snapshot_at':'2026-11-08 00:00:00'}]
    result['network_metrics']=[]
    for row in cpu['results']:
        stamp=datetime.fromisoformat(row['DateTime'].replace('Z','+00:00'))
        hour=int((stamp-datetime(2026,11,1,tzinfo=timezone.utc)).total_seconds()/3600)
        node=row['NodeID']
        response=float(12+node%100*3+hour%5)
        loss=0.0
        if node==201 and 84<=hour<87:
            response,loss=250.0,20.0
        if node==202 and hour==70:
            response,loss=None,100.0
        if node==203 and hour==90:
            response=None
        result['network_metrics'].append({'device_id':node,'collected_at':stamp.strftime('%Y-%m-%d %H:%M:%S'),
                                          'response_ms':response,'packet_loss_pct':loss})
    result['alert_definitions']=[{'id':1,'name':'High response time','severity':'critical'},
                                 {'id':2,'name':'High CPU average','severity':'warning'},
                                 {'id':3,'name':'Packet loss','severity':'critical'}]
    def alert(id,rule,node,trigger,ack,clear):
        return dict(id=id,alert_id=rule,device_id=node,triggered_at=trigger,acknowledged_at=ack,cleared_at=clear)
    result['alert_occurrences']=[
        alert(1,1,201,'2026-11-04 12:00:00','2026-11-04 12:05:00','2026-11-04 12:45:00'),
        alert(2,1,201,'2026-11-04 13:00:00',None,'2026-11-04 13:10:00'),
        alert(3,1,201,'2026-11-04 14:00:00','2026-11-04 14:20:00',None),
        alert(4,2,101,'2026-11-01 09:00:00','2026-11-01 09:10:00','2026-11-01 17:00:00'),
        alert(5,2,101,'2026-11-02 09:00:00',None,'2026-11-02 17:00:00'),
        alert(6,2,101,'2026-11-03 09:00:00','2026-11-03 09:05:00','2026-11-03 17:00:00'),
        alert(7,3,202,'2026-11-03 22:00:00','2026-11-03 22:02:00','2026-11-03 22:10:00'),
        alert(8,3,202,'2026-11-05 10:00:00',None,'2026-11-05 10:01:00'),
        alert(9,3,202,'2026-11-05 10:05:00',None,'2026-11-05 10:06:00'),
        alert(10,3,202,'2026-11-05 10:10:00',None,None),
        alert(11,1,301,'2026-11-07 23:30:00',None,None),
        alert(12,2,302,'2026-11-07 23:50:00','2026-11-07 23:55:00','2026-11-07 23:58:00'),
    ]
    return result


def create_snapshot(destination):
    with tempfile.TemporaryDirectory() as directory:
        source=Path(directory)/'operations.json'
        source.write_text(json.dumps(payload()))
        return import_snapshot(source,destination,provenance={'source':'solarwinds_orion','simulated':True,'metric_kind':'interval_average'})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination')
    args=parser.parse_args()
    print(json.dumps(create_snapshot(args.destination)))


if __name__=='__main__':
    main()
