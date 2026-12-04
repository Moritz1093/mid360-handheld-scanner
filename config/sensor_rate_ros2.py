#!/usr/bin/env python3
"""Measures the rates of /livox/lidar and /livox/imu (ROS 2) and prints JSON.

    python3 /config/sensor_rate_ros2.py [seconds]
    → {"lidar": {"hz": 10.0, "count": 30, "type": "livox_ros_driver2/msg/CustomMsg"}, "imu": {...}}

Subscribes raw (no deserialisation); the message type is read from the graph.
"""
import json
import sys
import time

import rclpy
from rclpy.qos import qos_profile_sensor_data
from rosidl_runtime_py.utilities import get_message

TOPICS = {'lidar': '/livox/lidar', 'imu': '/livox/imu'}
WINDOW = float(sys.argv[1]) if len(sys.argv) > 1 else 3.0


def main():
    rclpy.init()
    node = rclpy.create_node('scanner_sensor_rate')
    stamps = {k: [] for k in TOPICS}
    types = {}

    # discovery: wait up to 3 s until both topics are visible with their type
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline and len(types) < len(TOPICS):
        known = dict(node.get_topic_names_and_types())
        for key, topic in TOPICS.items():
            if topic in known and key not in types:
                types[key] = known[topic][0]
        rclpy.spin_once(node, timeout_sec=0.1)

    subs = []
    for key, typ in types.items():
        cb = (lambda k: (lambda _msg: stamps[k].append(time.monotonic())))(key)
        subs.append(node.create_subscription(get_message(typ), TOPICS[key], cb,
                                             qos_profile_sensor_data, raw=True))
    # settling: right after subscribing, messages arrive in bursts → discard 0.5 s
    warm = time.monotonic() + 0.5
    while time.monotonic() < warm:
        rclpy.spin_once(node, timeout_sec=0.05)
    for ts in stamps.values():
        ts.clear()
    end = time.monotonic() + WINDOW
    while time.monotonic() < end:
        rclpy.spin_once(node, timeout_sec=0.05)

    out = {}
    for key in TOPICS:
        ts = stamps[key]
        hz = (len(ts) - 1) / (ts[-1] - ts[0]) if len(ts) > 1 and ts[-1] > ts[0] else 0.0
        out[key] = {'hz': round(hz, 2), 'count': len(ts), 'type': types.get(key)}
    print(json.dumps(out))
    node.destroy_node()
    rclpy.shutdown()


if __name__ == '__main__':
    main()
