"""Sensor status: briefly measures the LiDAR and IMU rates inside the container (config/sensor_rate_ros*.py)."""
import json
import logging
import threading
import time

from . import config, docker_cmd

log = logging.getLogger(__name__)
_cache = {'t': 0.0, 'ros': None, 'data': None}
_lock = threading.Lock()


def _judge(data):
    for key, expected in config.EXPECTED_HZ.items():
        d = data.setdefault(key, {'hz': 0.0, 'count': 0, 'type': None})
        d['expected_hz'] = expected
        d['ok'] = abs(d['hz'] - expected) <= expected * config.SENSOR_TOLERANCE
    data['ok'] = all(data[k]['ok'] for k in config.EXPECTED_HZ)
    return data


def measure(ros, force=False):
    """The result is cached for SENSOR_CACHE_S; parallel calls wait for a single measurement."""
    with _lock:
        if (not force and _cache['ros'] == ros and _cache['data']
                and time.monotonic() - _cache['t'] < config.SENSOR_CACHE_S):
            return _cache['data']
        info = config.ROS[ros]
        cmd = f'{info["src"]} && {info["sensor_cmd"]} {config.SENSOR_WINDOW_S}'
        p = docker_cmd.sh(info['container'], cmd, timeout=20, check=False)
        try:
            data = json.loads(p.stdout.strip().splitlines()[-1])
        except (IndexError, json.JSONDecodeError):
            log.warning('Sensor measurement failed: %s', (p.stderr or p.stdout)[-300:])
            data = {'error': 'Measurement failed'}
        data = _judge(data)
        data['measured_at'] = time.time()
        _cache.update(t=time.monotonic(), ros=ros, data=data)
        return data
