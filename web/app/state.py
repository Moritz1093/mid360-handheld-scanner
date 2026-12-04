"""Persistent state in ~/scanner/state/state.json: last used container, settings per ROS version,
running recording (so the backend finds a still running recording again after a restart)."""
import copy
import json
import os

from . import config

_DEFAULT = {
    'ros': 2,
    'settings': {str(k): dict(v) for k, v in config.DEFAULTS.items()},
    'recording': None,      # {'name', 'ros', 'started', 'cmd', 'settings'}
    'last_scan': None,      # {'name', 'ros', 'closed', 'stopped', 'reason', 'size_bytes'}
}


def load():
    try:
        with open(config.STATE_FILE) as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        data = {}
    merged = copy.deepcopy(_DEFAULT)
    merged.update({k: v for k, v in data.items() if k in _DEFAULT})
    for k, v in _DEFAULT['settings'].items():
        merged['settings'].setdefault(k, dict(v))
    return merged


def save(data):
    """Write atomically (tmp + fsync + rename) so a power loss never leaves a half-written file."""
    config.STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = config.STATE_FILE.with_suffix('.tmp')
    with open(tmp, 'w') as f:
        json.dump(data, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, config.STATE_FILE)
