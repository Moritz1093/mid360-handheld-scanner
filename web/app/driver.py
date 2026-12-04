"""Livox driver inside the container. Runs via docker exec -d, PID in /tmp/driver.pid (inside the container).
It is restarted when the format changes. ROS 1: roslaunch also starts the ROS master."""
import logging
import time

from . import config, docker_cmd

log = logging.getLogger(__name__)
PIDFILE = '/tmp/driver.pid'
LOGFILE = '/tmp/driver.log'


def running(ros):
    return docker_cmd.pid_alive(config.ROS[ros]['container'], PIDFILE)


def start(ros, fmt):
    info = config.ROS[ros]
    c = info['container']
    if running(ros):
        stop(ros)
    xfer = config.FORMATS[fmt]
    # $$ = PID of this bash; exec replaces it with launch → the PID stays the same
    docker_cmd.sh_detached(c, f'{info["src"]} && echo $$ > {PIDFILE} && '
                              f'exec {info["launch"]} xfer_format:={xfer} > {LOGFILE} 2>&1')
    time.sleep(1.0)
    if not running(ros):
        tail = docker_cmd.sh(c, f'tail -5 {LOGFILE}', check=False).stdout
        raise RuntimeError(f'Driver does not start: {tail.strip()}')
    log.info('Driver ROS %s started (xfer_format=%s)', ros, xfer)


def stop(ros):
    """SIGINT to launch, wait; only then kill hard (the driver does not write any data)."""
    c = config.ROS[ros]['container']
    if not docker_cmd.pid_alive(c, PIDFILE):
        return
    docker_cmd.send_signal(c, PIDFILE, 'INT')
    deadline = time.monotonic() + config.DRIVER_STOP_TIMEOUT_S
    while time.monotonic() < deadline and docker_cmd.pid_alive(c, PIDFILE):
        time.sleep(0.3)
    if docker_cmd.pid_alive(c, PIDFILE):
        log.warning('Driver does not react to SIGINT, killing it')
        docker_cmd.send_signal(c, PIDFILE, 'KILL')
        docker_cmd.sh(c, 'pkill -9 -f livox_ros_driver2_node', check=False)
    docker_cmd.sh(c, f'rm -f {PIDFILE}', check=False)
    log.info('Driver ROS %s stopped', ros)
