"""Deterministic Orion-shaped week of illustrative monitoring records."""
import argparse
import json
import random
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from network_sql.adapters.solarwinds import import_orion


def responses():
    nodes = [
        (101,'demo-west-router','Demo West','router'),
        (102,'demo-west-switch','Demo West','switch'),
        (201,'demo-central-router','Demo Central','router'),
        (202,'demo-central-switch','Demo Central','switch'),
        (203,'demo-central-firewall','Demo Central','firewall'),
        (301,'demo-east-router','Demo East','router'),
        (302,'demo-east-switch','Demo East','switch'),
        (303,'demo-east-controller','Demo East','wireless controller'),
    ]
    inventory = {'results':[dict(zip(('NodeID','Caption','Site','DeviceType'),node)) for node in nodes]}
    rng = random.Random(73)
    start = datetime(2026,11,1,tzinfo=timezone.utc)
    rows = []
    for hour in range(168):
        stamp = (start+timedelta(hours=hour)).isoformat().replace('+00:00','Z')
        for node_id,*_ in nodes:
            # Missing measurements are deliberate gaps; they do not imply outages.
            if node_id == 303 or (node_id == 202 and 60 <= hour < 65):
                continue
            high_cpu = (node_id == 101 and 9 <= hour % 24 < 17) or (node_id == 201 and 84 <= hour < 87)
            cpu = rng.randint(91,98) if high_cpu else rng.randint(18,65)
            memory = rng.randint(82,94) if node_id == 201 else rng.randint(25,68)
            rows.append({'NodeID':node_id,'DateTime':stamp,'AvgLoad':cpu,'AvgPercentMemoryUsed':memory})
    return inventory, {'results':rows}


def create_snapshot(destination):
    inventory, history = responses()
    with tempfile.TemporaryDirectory() as directory:
        nodes, metrics = Path(directory)/'nodes.json', Path(directory)/'history.json'
        nodes.write_text(json.dumps(inventory))
        metrics.write_text(json.dumps(history))
        return import_orion(nodes, metrics, destination, simulated=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination')
    args=parser.parse_args()
    try:
        counts=create_snapshot(args.destination)
    except (ValueError,OSError) as error:
        parser.exit(2,f'Demo creation failed: {error}\n')
    print('Created simulated Orion week: '+json.dumps(counts))


if __name__=='__main__':
    main()
