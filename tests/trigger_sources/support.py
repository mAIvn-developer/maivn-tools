from __future__ import annotations

import json
from pathlib import Path

from maivn._internal.local_file_security import private_directory, private_file

BASE = 'https://test.invalid'
ARGS = ['--project-id', 'A', '--base-url', BASE, '--connection-id', 'c1']


def setup_file(tmp_path: Path, **updates: str) -> Path:
    path = tmp_path / 'private' / 'setup.json'
    private_directory(path.parent)
    data = {
        'setup_kind': 'incoming_webhook',
        'project_id': 'A',
        'connection_id': 'c1',
        'callback_url': BASE + '/v1/connections/c1/events',
        'one_time_secret': 'never-log-this',
        **updates,
    }
    path.write_text(json.dumps(data), encoding='utf-8')
    path.chmod(0o600)
    private_file(path, created=True)
    return path
