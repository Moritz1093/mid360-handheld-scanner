"""Free space, remaining recording time and the 30-minute check."""
import shutil
from pathlib import Path

from . import config


def expected_rate(ros, settings):
    """Expected data rate in bytes/s including the safety margin."""
    key = (ros, settings['storage'], settings['format'], bool(settings['compression']))
    return config.RATES_MB_S[key] * 1e6 * config.RATE_SAFETY


def plan(free_bytes, rate_bytes_s, reserve=config.RESERVE_BYTES, minutes=config.SCAN_MINUTES):
    """How long will the space last? Is it enough for a full scan?"""
    usable = max(0, free_bytes - reserve)
    need = rate_bytes_s * minutes * 60
    return {
        'free_bytes': free_bytes,
        'reserve_bytes': reserve,
        'expected_rate_mb_s': round(rate_bytes_s / 1e6, 2),
        'need_bytes': int(need),
        'remaining_min': int(usable / rate_bytes_s // 60) if rate_bytes_s else None,
        'fits_full_scan': usable >= need,
    }


def free_bytes(path=config.BAGS_HOST):
    return shutil.disk_usage(path).free


def dir_size(path):
    p = Path(path)
    if not p.exists():
        return 0
    return sum(f.stat().st_size for f in p.rglob('*') if f.is_file())
