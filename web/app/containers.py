"""Which container is running, switching. Start/stop via the existing scripts
(they hold the lock against two containers running at the same time)."""
import logging
import subprocess

from . import config, docker_cmd

log = logging.getLogger(__name__)


def running_ros():
    """1, 2 or None. If both are running (against the rule), that is an error."""
    up = [ros for ros, info in config.ROS.items() if docker_cmd.is_running(info['container'])]
    if len(up) > 1:
        raise RuntimeError('Both containers are running – this must not happen. Stop one manually.')
    return up[0] if up else None


def _script(ros, action):
    script = str(config.ROS[ros]['script'])
    p = subprocess.run([script, action], capture_output=True, text=True, timeout=60)
    if p.returncode != 0:
        raise RuntimeError(f'{script} {action}: {(p.stderr or p.stdout).strip()}')
    log.info('%s %s ok', script, action)


def start(ros):
    _script(ros, 'start')


def stop(ros):
    _script(ros, 'stop')
