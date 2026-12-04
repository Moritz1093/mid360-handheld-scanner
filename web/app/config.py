"""Fixed scanner settings: paths, containers, defaults, data rates (measured on the VIM3)."""
import os
from pathlib import Path

HOME = Path(os.environ.get('SCANNER_HOME', Path.home()))
BASE = HOME / 'scanner'
SCRIPTS = BASE / 'scripts'
BAGS_HOST = BASE / 'bags'            # on the host
BAGS_CONT = '/bags'                  # the same folder inside the container
STATE_FILE = BASE / 'state' / 'state.json'
EXPORTS_FILE = BASE / 'state' / 'exports.json'   # which scans are on the stick (verified)
STICK_MOUNT = Path('/mnt/stick')
STICK_SUBDIR = 'scans'                           # layout: /mnt/stick/scans/<scan name>/
STICK_MARGIN_BYTES = int(200e6)                  # spare space on the stick beyond the scan size
COPY_CHUNK = 4 << 20
COPY_FSYNC_EVERY = 128 << 20                     # fsync regularly: honest progress, little dirty cache
LOG_FILE = HOME / 'logs' / 'scanner-web.log'

# Reserve for the system: below this the recording stops automatically (via SIGINT).
# Override SCANNER_RESERVE_BYTES only to test the automatic stop
RESERVE_BYTES = int(float(os.environ.get('SCANNER_RESERVE_BYTES', 1.5e9)))
# safety margin on the measured data rate for remaining time / 30-min check
RATE_SAFETY = 1.10
SCAN_MINUTES = 30

WATCHDOG_INTERVAL_S = 2.0
STALL_S = 10                         # this long without the recording growing → alarm "no data"
RECORDER_STOP_TIMEOUT_S = 60        # wait this long for a clean close (never kill -9)
DRIVER_STOP_TIMEOUT_S = 10
SENSOR_WINDOW_S = 3.0
SENSOR_CACHE_S = 5.0
SENSOR_TOLERANCE = 0.10             # ±10 % around the target value = green

TOPIC_LIDAR = '/livox/lidar'
TOPIC_IMU = '/livox/imu'
EXPECTED_HZ = {'lidar': 10.0, 'imu': 200.0}

ROS = {
    1: {
        'container': 'scanner-ros1',
        'script': SCRIPTS / 'ros1_container.sh',
        'src': 'source /opt/ros/noetic/setup.bash && source /ws/install/setup.bash',
        'launch': 'roslaunch /config/livox_mid360.launch',
        'sensor_cmd': 'python3 /config/sensor_rate_ros1.py',
        'storages': ['bag'],
        'compression_name': 'lz4',
    },
    2: {
        'container': 'scanner-ros2',
        'script': SCRIPTS / 'ros2_container.sh',
        'src': 'source /opt/ros/humble/setup.bash && source /ws/install/setup.bash',
        'launch': 'ros2 launch /config/livox_mid360_launch.py',
        'sensor_cmd': 'python3 /config/sensor_rate_ros2.py',
        'storages': ['mcap', 'sqlite3'],
        'compression_name': 'zstd',
    },
}

FORMATS = {'custom': 1, 'pc2': 0}   # name → xfer_format of the driver

# Defaults: CustomMsg + compression; ROS 2 with mcap
DEFAULTS = {
    1: {'format': 'custom', 'compression': True, 'storage': 'bag'},
    2: {'format': 'custom', 'compression': True, 'storage': 'mcap'},
}

# Measured data rates in MB/s on the VIM3: (ros, storage, format, compression)
RATES_MB_S = {
    (2, 'sqlite3', 'pc2', False): 5.30, (2, 'sqlite3', 'pc2', True): 2.71,
    (2, 'sqlite3', 'custom', False): 4.09, (2, 'sqlite3', 'custom', True): 3.05,
    (2, 'mcap', 'pc2', False): 5.28, (2, 'mcap', 'pc2', True): 3.04,
    (2, 'mcap', 'custom', False): 4.08, (2, 'mcap', 'custom', True): 3.57,
    (1, 'bag', 'pc2', False): 5.28, (1, 'bag', 'pc2', True): 3.35,
    (1, 'bag', 'custom', False): 3.88, (1, 'bag', 'custom', True): 3.27,
}
