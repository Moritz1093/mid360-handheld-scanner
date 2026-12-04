"""Recording inside the container. Runs via docker exec -d, PID in /tmp/recorder.pid (inside the container).

ALWAYS stop with SIGINT to exactly this process (never kill -9) so the bag is closed cleanly:
- ROS 2: `ros2 bag record` is one process, SIGINT → writes the mcap summary/metadata.yaml
- ROS 1: `rosrun rosbag record` replaces itself via exec with the C++ program `record`, SIGINT → .active → .bag.
  (Not `rosbag record`: that Python wrapper ignores SIGINT and passes SIGTERM on uncleanly.)
One scan = one folder in ~/scanner/bags/<name>/, no split files.
"""
import logging
import time

from . import config, docker_cmd

log = logging.getLogger(__name__)
PIDFILE = '/tmp/recorder.pid'
LOGFILE = '/tmp/recorder.log'
TOPICS = f'{config.TOPIC_LIDAR} {config.TOPIC_IMU}'


def build_command(ros, name, settings):
    out = f'{config.BAGS_CONT}/{name}'
    if ros == 1:
        lz4 = ' --lz4' if settings['compression'] else ''
        return f'rosrun rosbag record{lz4} -O {out}/{name}.bag {TOPICS}'
    st = settings['storage']
    args = ''
    if settings['compression']:
        args = (' --storage-preset-profile zstd_fast' if st == 'mcap'
                else ' --compression-mode message --compression-format zstd')
    return f'ros2 bag record -s {st}{args} -o {out} {TOPICS}'


def running(ros):
    return docker_cmd.pid_alive(config.ROS[ros]['container'], PIDFILE)


def start(ros, name, settings):
    info = config.ROS[ros]
    c = info['container']
    if running(ros):
        raise RuntimeError('A recording is already running')
    if ros == 1:   # rosbag does not create the folder itself; ros2 bag on the other hand wants it NOT to exist
        (config.BAGS_HOST / name).mkdir()
    cmd = build_command(ros, name, settings)
    docker_cmd.sh_detached(c, f'{info["src"]} && echo $$ > {PIDFILE} && exec {cmd} > {LOGFILE} 2>&1')
    time.sleep(2.0)
    if not running(ros):
        tail = docker_cmd.sh(c, f'tail -5 {LOGFILE}', check=False).stdout
        raise RuntimeError(f'Recording does not start: {tail.strip()}')
    log.info('Recording started: %s (%s)', name, cmd)
    return cmd


def stop(ros, name=None):
    """SIGINT and wait until the recorder has exited. Returns True if it exited cleanly."""
    c = config.ROS[ros]['container']
    if not running(ros):
        return True
    docker_cmd.send_signal(c, PIDFILE, 'INT')
    deadline = time.monotonic() + config.RECORDER_STOP_TIMEOUT_S
    while time.monotonic() < deadline:
        if not running(ros):
            break
        time.sleep(0.3)
    else:
        log.error('Recorder did not exit after %s s – NOT killed', config.RECORDER_STOP_TIMEOUT_S)
        return False
    docker_cmd.sh(c, f'rm -f {PIDFILE}', check=False)
    if name:   # put the recorder log next to the recording
        docker_cmd.sh(c, f'cp {LOGFILE} {config.BAGS_CONT}/{name}/record.log', check=False)
    log.info('Recording stopped: %s', name)
    return True
