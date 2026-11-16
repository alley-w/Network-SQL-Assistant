"""Authored Orion-shaped alert and network-quality investigation snapshot."""
import argparse
import json
import tempfile
from datetime import datetime,timedelta,timezone
from pathlib import Path

from network_sql.adapters.solarwinds import normalize
from network_sql.adapters.orion_operations import import_bundle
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



def export_bundle():
    """Produce an authored export in the documented adapter envelope."""
    data=payload()
    def iso(value): return value.replace(' ','T')+'Z'
    nodes=[{'NodeID':d['id'],'Caption':d['hostname'],
            'Site':next(s['name'] for s in data['sites'] if s['id']==d['site_id']),
            'DeviceType':d['device_type']} for d in data['devices']]
    pairs={}
    for occurrence in data['alert_occurrences']:
        pair=(occurrence['alert_id'],occurrence['device_id'])
        if pair not in pairs: pairs[pair]=1001+len(pairs)
    objects=[{'AlertObjectID':identity,'AlertID':pair[0],'NodeID':pair[1],'EntityType':'Orion.Nodes'} for pair,identity in pairs.items()]
    history=[]
    for occurrence in data['alert_occurrences']:
        for kind,key in [(0,'triggered_at'),(2,'acknowledged_at'),(1,'cleared_at')]:
            if occurrence[key] is not None:
                history.append({'AlertHistoryID':len(history)+1,'AlertActiveID':occurrence['id'],
                                'AlertObjectID':pairs[(occurrence['alert_id'],occurrence['device_id'])],'EventType':kind,'TimeStamp':iso(occurrence[key])})
    return {'simulated':True,'snapshot_at':'2026-11-08T00:00:00Z','nodes':{'results':nodes},
            'cpu_history':{'results':[{'NodeID':r['device_id'],'DateTime':iso(r['collected_at']),'AvgLoad':r['cpu_pct'],'AvgPercentMemoryUsed':r['memory_pct']} for r in data['device_metrics']]},
            'network_history':{'results':[{'NodeID':r['device_id'],'DateTime':iso(r['collected_at']),'AvgResponseTime':r['response_ms'],'PercentLoss':r['packet_loss_pct']} for r in data['network_metrics']]},
            'alert_configurations':{'results':[{'AlertID':r['id'],'Name':r['name'],'Severity':2 if r['severity']=='critical' else 1} for r in data['alert_definitions']]},
            'alert_objects':{'results':objects},'alert_history':{'results':history}}

def create_snapshot(destination):
    with tempfile.TemporaryDirectory() as directory:
        source=Path(directory)/'operations.json'
        source.write_text(json.dumps(export_bundle()))
        return import_bundle(source,destination,simulated=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination')
    args=parser.parse_args()
    print(json.dumps(create_snapshot(args.destination)))


if __name__=='__main__':
    main()
