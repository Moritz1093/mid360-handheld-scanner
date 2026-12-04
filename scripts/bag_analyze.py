#!/usr/bin/env python3
"""Evaluates the test recordings (runs inside the container, needs python3-yaml).

    docker run --rm -i -v ~/scanner/bags/test_mcap:/bags:ro -v ~/logs/bagtest_mcap:/logs:ro \
        scanner-ros2:humble python3 - /bags /logs < bag_analyze.py

Reads metadata.yaml of every recording plus mpstat/pidstat/temp from the log folder.
"""
import os
import sys
import yaml

BAGS = sys.argv[1] if len(sys.argv) > 1 else '/bags/test'
LOGS = sys.argv[2] if len(sys.argv) > 2 else None
RATES = {'/livox/lidar': 10.0, '/livox/imu': 200.0}
ORDER = ['pc2_none', 'pc2_zstd', 'pc2_lz4', 'custom_none', 'custom_zstd', 'custom_lz4']


def bag_stats_ros1(path, parts):
    import rosbag
    counts, size, t0, t1, comp = {}, 0, None, None, set()
    for fn in parts:
        full = os.path.join(path, fn)
        size += os.path.getsize(full)
        with rosbag.Bag(full) as b:
            for topic, info in b.get_type_and_topic_info().topics.items():
                counts[topic] = counts.get(topic, 0) + info.message_count
            t0 = b.get_start_time() if t0 is None else min(t0, b.get_start_time())
            t1 = b.get_end_time() if t1 is None else max(t1, b.get_end_time())
            comp.add(b.get_compression_info().compression)
    return t1 - t0, size, counts, len(parts), 'ros1', '/'.join(sorted(comp))


def bag_stats(path):
    parts = sorted(fn for fn in os.listdir(path) if fn.endswith('.bag'))
    if parts:
        return bag_stats_ros1(path, parts)
    with open(os.path.join(path, 'metadata.yaml')) as f:
        info = yaml.safe_load(f)['rosbag2_bagfile_information']
    dur = info['duration']['nanoseconds'] / 1e9
    size = sum(os.path.getsize(os.path.join(path, fn)) for fn in os.listdir(path)
               if fn != 'metadata.yaml')
    counts = {t['topic_metadata']['name']: t['message_count']
              for t in info['topics_with_message_count']}
    files = len(info.get('relative_file_paths', []))
    return dur, size, counts, files, info.get('compression_mode', ''), info.get('compression_format', '')


def mpstat_cpu(fn):
    vals = []
    for line in open(fn):
        p = line.split()
        if len(p) > 3 and p[1] == 'all' and not line.startswith('Average'):
            vals.append(100.0 - float(p[-1]))
        elif len(p) > 3 and p[2] == 'all':            # 12h format with AM/PM
            vals.append(100.0 - float(p[-1]))
    return (sum(vals) / len(vals), max(vals)) if vals else (float('nan'),) * 2


def pidstat_cpu(fn, needle):
    """Sum of %CPU of all matching processes per interval, then the mean over the intervals.
    (Wrappers like bash/timeout/docker CLI also match the search text but contribute ~0.)
    %CPU is per core: 100 % = one full core of 6."""
    per_t = {}
    for line in open(fn):
        if needle in line and not line.startswith('#'):
            p = line.split()
            off = 1 if len(p) > 1 and p[1] in ('AM', 'PM') else 0   # 12h time shifts the columns
            try:
                key = ' '.join(p[:1 + off])
                per_t[key] = per_t.get(key, 0.0) + float(p[7 + off])   # %CPU column
            except (IndexError, ValueError):
                pass
    return sum(per_t.values()) / len(per_t) if per_t else float('nan')


def temps(fn):
    soc = [int(l.split()[1]) / 1000 for l in open(fn) if len(l.split()) == 3]
    return (sum(soc) / len(soc), max(soc)) if soc else (float('nan'),) * 2


print('| Combination | Duration s | Size MB | MB/s | GB/h | Files | Scans actual/expected | IMU actual/expected | '
      'CPU total avg/max % | Driver % | Recorder % | SoC °C avg/max |')
print('|' + '---|' * 12)
for name in ORDER:
    path = os.path.join(BAGS, name)
    if not os.path.isdir(path):
        continue
    dur, size, counts, files, mode, fmt = bag_stats(path)
    mb = size / 1e6
    row = [name, f'{dur:.1f}', f'{mb:.0f}', f'{mb / dur:.2f}', f'{mb / dur * 3.6:.1f}', str(files)]
    for topic in ('/livox/lidar', '/livox/imu'):
        expected = round(dur * RATES[topic]) + 1
        actual = counts.get(topic, 0)
        row.append(f'{actual}/{expected} ({(actual - expected) / expected * 100:+.2f} %)')
    if LOGS:
        avg, mx = mpstat_cpu(os.path.join(LOGS, name + '.mpstat'))
        row.append(f'{avg:.1f}/{mx:.1f}')
        row.append(f'{pidstat_cpu(os.path.join(LOGS, name + ".pidstat"), "livox_ros_driver2_node"):.0f}')
        rec = 'rosbag/record' if mode == 'ros1' else 'bag record'   # ROS 1: /opt/ros/noetic/lib/rosbag/record
        row.append(f'{pidstat_cpu(os.path.join(LOGS, name + ".pidstat"), rec):.0f}')
        tavg, tmax = temps(os.path.join(LOGS, name + '.temp'))
        row.append(f'{tavg:.1f}/{tmax:.1f}')
    print('| ' + ' | '.join(row) + ' |')
