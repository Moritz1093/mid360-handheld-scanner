#!/usr/bin/env python3
"""Measures the rates of /livox/lidar and /livox/imu (ROS 1) and prints JSON.

    python3 /config/sensor_rate_ros1.py [seconds]
    → {"lidar": {"hz": 10.0, "count": 30, "type": "livox_ros_driver2/CustomMsg"}, "imu": {...}}

Subscribes with rospy.AnyMsg (no deserialisation). Needs a running ROS master (comes with roslaunch).
"""
import json
import sys
import time

import rosgraph
import rospy

TOPICS = {'lidar': '/livox/lidar', 'imu': '/livox/imu'}
WINDOW = float(sys.argv[1]) if len(sys.argv) > 1 else 3.0


def main():
    if not rosgraph.is_master_online():
        out = {k: {'hz': 0.0, 'count': 0, 'type': None} for k in TOPICS}   # Python 3.8: no dict | dict
        out['error'] = 'no ROS master'
        print(json.dumps(out))
        return
    rospy.init_node('scanner_sensor_rate', anonymous=True, disable_signals=True)
    stamps = {k: [] for k in TOPICS}
    subs = [rospy.Subscriber(topic, rospy.AnyMsg,
                             (lambda k: (lambda _m: stamps[k].append(time.monotonic())))(key),
                             queue_size=1000)
            for key, topic in TOPICS.items()]
    time.sleep(0.5)                      # let the connection come up, count only after that
    for k in stamps:
        stamps[k].clear()
    time.sleep(WINDOW)
    for s in subs:
        s.unregister()
    types = dict(rospy.get_published_topics())   # only after measuring: still empty right after the driver starts

    out = {}
    for key, topic in TOPICS.items():
        ts = list(stamps[key])
        hz = (len(ts) - 1) / (ts[-1] - ts[0]) if len(ts) > 1 and ts[-1] > ts[0] else 0.0
        out[key] = {'hz': round(hz, 2), 'count': len(ts), 'type': types.get(topic)}
    print(json.dumps(out))


if __name__ == '__main__':
    main()
