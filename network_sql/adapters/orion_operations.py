"""Map a complete exported Orion bundle; no authentication or network calls."""
import argparse
import json
import tempfile
from pathlib import Path
from network_sql.adapters.solarwinds import normalize,utc_timestamp,required
from network_sql.import_snapshot import import_snapshot

SEVERITY={0:'info',1:'warning',2:'critical',3:'serious',4:'notice'}


def rows(response,label):
    if not isinstance(response,dict) or not isinstance(response.get('results'),list) or not all(isinstance(row,dict) for row in response['results']):
        raise ValueError(f'{label} must contain a results array of objects.')
    return response['results']


def positive(value,label):
    if type(value) is not int or not 0<value<=9223372036854775807:
        raise ValueError(f'{label} must be a positive SQLite-compatible integer.')
    return value


def normalize_bundle(bundle):
    names={'nodes','cpu_history','network_history','alert_configurations','alert_objects','alert_history','snapshot_at'}
    if not isinstance(bundle,dict) or set(bundle)-{'simulated'}!=names:
        raise ValueError('Operational bundle requires nodes, cpu_history, network_history, alert_configurations, alert_objects, alert_history, and snapshot_at.')
    if 'simulated' in bundle and type(bundle['simulated']) is not bool:
        raise ValueError('The optional simulated provenance flag must be a boolean.')
    result=normalize(bundle['nodes'],bundle['cpu_history'],allow_empty_history=True)
    result['snapshot_context']=[{'snapshot_at':utc_timestamp(bundle['snapshot_at'])}]
    result['network_metrics']=[{'device_id':required(row,'NodeID'),'collected_at':utc_timestamp(required(row,'DateTime')),
                                'response_ms':row.get('AvgResponseTime'),'packet_loss_pct':required(row,'PercentLoss')}
                               for row in rows(bundle['network_history'],'Network history')]
    # Missing response fields must not silently masquerade as explicitly unknown measurements.
    if any('AvgResponseTime' not in row for row in rows(bundle['network_history'],'Network history')):
        raise ValueError('Network history requires AvgResponseTime; use explicit null for an unknown response.')
    result['alert_definitions']=[]
    definition_ids=set()
    for row in rows(bundle['alert_configurations'],'Alert configurations'):
        identity=positive(required(row,'AlertID'),'AlertID');severity=required(row,'Severity')
        if identity in definition_ids or type(severity) is not int or severity not in SEVERITY:
            raise ValueError('Alert IDs must be unique and Severity must use documented Orion codes 0–4.')
        definition_ids.add(identity)
        result['alert_definitions'].append({'id':identity,'name':required(row,'Name'),'severity':SEVERITY[severity]})
    objects={};object_pairs=set()
    device_ids={positive(row['id'],'NodeID') for row in result['devices']}
    for row in rows(bundle['alert_objects'],'Alert objects'):
        identity=positive(required(row,'AlertObjectID'),'AlertObjectID')
        if identity in objects or required(row,'EntityType')!='Orion.Nodes':
            raise ValueError('Only unique, node-scoped AlertObjects are supported. Interface/global/cumulative alerts need a richer entity model.')
        pair=(positive(required(row,'AlertID'),'AlertID'),positive(required(row,'NodeID'),'NodeID'))
        if pair in object_pairs or pair[0] not in definition_ids or pair[1] not in device_ids:
            raise ValueError('AlertObjects need unique rule/node pairs with known inventory and definitions.')
        object_pairs.add(pair)
        objects[identity]=pair
    groups={};event_ids=set()
    for row in rows(bundle['alert_history'],'Alert history'):
        identity=positive(required(row,'AlertHistoryID'),'AlertHistoryID')
        if identity in event_ids: raise ValueError('Duplicate AlertHistoryID.')
        event_ids.add(identity)
        kind=required(row,'EventType')
        if type(kind) is not int or kind not in range(9): raise ValueError('Unknown Orion alert history EventType.')
        stamp=utc_timestamp(required(row,'TimeStamp'))
        if stamp>result['snapshot_context'][0]['snapshot_at']: raise ValueError('Alert history extends past snapshot_at.')
        if kind in {3,4,5,6}: continue # Notes and action events are not trigger occurrences.
        if kind==7: raise ValueError('Unacknowledgment/re-acknowledgment histories require a full event-state model; this first adapter refuses to collapse them.')
        active=positive(required(row,'AlertActiveID'),'AlertActiveID')
        obj=positive(required(row,'AlertObjectID'),'AlertObjectID')
        if obj not in objects: raise ValueError('Alert history references an unknown AlertObjectID.')
        group=groups.setdefault(active,{'object':obj,'events':[]})
        if group['object']!=obj: raise ValueError('One AlertActiveID cannot map to multiple node objects in this adapter.')
        group['events'].append((stamp,identity,kind))
    result['alert_occurrences']=[]
    for active,group in sorted(groups.items()):
        ordered=sorted(group['events'])
        if ordered[0][2]!=0 or sum(kind==0 for _,_,kind in ordered)!=1:
            raise ValueError('Each occurrence needs exactly one trigger; incomplete exports cannot be reconstructed.')
        occurrence={'id':active,'alert_id':objects[group['object']][0],'device_id':objects[group['object']][1],
                    'triggered_at':ordered[0][0],'acknowledged_at':None,'cleared_at':None}
        for stamp,_,kind in ordered[1:]:
            if occurrence['cleared_at'] is not None: raise ValueError('Lifecycle event after clearance; verify export identity and completeness.')
            if kind==2:
                if occurrence['acknowledged_at'] is not None: raise ValueError('Multiple acknowledgment events are not representable by this adapter.')
                occurrence['acknowledged_at']=stamp
            elif kind in {1,8}: occurrence['cleared_at']=stamp
        result['alert_occurrences'].append(occurrence)
    return result


def import_bundle(source,destination,*,simulated=False):
    source=Path(source)
    if source.stat().st_size>20_000_000: raise ValueError('Bundle must be at most 20 MB.')
    bundle=json.loads(source.read_text())
    payload=normalize_bundle(bundle)
    simulated=simulated or bundle.get('simulated',False)
    with tempfile.TemporaryDirectory() as directory:
        normalized=Path(directory)/'normalized.json';normalized.write_text(json.dumps(payload))
        return import_snapshot(normalized,destination,provenance={'source':'solarwinds_orion','simulated':simulated,'metric_kind':'interval_average'})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle');parser.add_argument('destination');parser.add_argument('--simulated',action='store_true')
    args=parser.parse_args()
    try: print(json.dumps(import_bundle(args.bundle,args.destination,simulated=args.simulated)))
    except (ValueError,OSError) as error: parser.exit(2,f'Operational Orion import failed: {error}\n')


if __name__=='__main__': main()
