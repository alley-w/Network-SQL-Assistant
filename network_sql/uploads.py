"""Validate local upload bytes and publish a uniquely named immutable snapshot."""
import tempfile
import uuid
from pathlib import Path

from network_sql.adapters.solarwinds import import_orion
from network_sql.import_snapshot import import_snapshot

MAX_UPLOAD_BYTES = 20_000_000


def import_uploads(kind, files, *, directory=Path('data/imports'), simulated=False):
    expected = 1 if kind == 'normalized' else 2 if kind == 'orion' else None
    if expected is None:
        raise ValueError('Choose a supported export format.')
    if len(files) != expected or any(not isinstance(content, bytes) or not content for content in files):
        raise ValueError(f'Provide {expected} nonempty JSON file(s).')
    if any(len(content) > MAX_UPLOAD_BYTES for content in files):
        raise ValueError('Each upload must be at most 20 MB.')
    directory = Path(directory)
    destination = directory / f'snapshot-{uuid.uuid4().hex}.db'
    with tempfile.TemporaryDirectory() as temporary:
        paths = []
        for index, content in enumerate(files):
            path = Path(temporary) / f'export-{index}.json'
            path.write_bytes(content)
            paths.append(path)
        if kind == 'orion':
            counts = import_orion(*paths, destination, simulated=simulated)
        else:
            counts = import_snapshot(paths[0], destination)
    return destination, counts
