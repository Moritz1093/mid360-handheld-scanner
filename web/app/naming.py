"""Scan names: 2026-11-21_1430_ros2_custom_forest1"""
import re
from datetime import datetime
from pathlib import Path

_UMLAUTE = str.maketrans({'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'ß': 'ss'})
MAX_LABEL = 32


def clean_label(label):
    """Free text → only a-z, 0-9, _ and -; spaces become -. Empty stays empty."""
    s = (label or '').strip().lower().translate(_UMLAUTE)
    s = re.sub(r'\s+', '-', s)
    s = re.sub(r'[^a-z0-9_-]', '', s)
    s = re.sub(r'-{2,}', '-', s).strip('-_')
    return s[:MAX_LABEL]


def scan_name(ros, fmt, label='', now=None):
    now = now or datetime.now()
    parts = [now.strftime('%Y-%m-%d_%H%M'), f'ros{ros}', fmt]
    lab = clean_label(label)
    if lab:
        parts.append(lab)
    return '_'.join(parts)


def unique_name(name, bags_dir):
    """Appends _2, _3 … if the folder already exists (two scans in the same minute)."""
    bags_dir = Path(bags_dir)
    if not (bags_dir / name).exists():
        return name
    i = 2
    while (bags_dir / f'{name}_{i}').exists():
        i += 1
    return f'{name}_{i}'
