"""Thin wrapper around the docker CLI (runs as user khadas, group docker)."""
import logging
import subprocess

log = logging.getLogger(__name__)


class DockerError(RuntimeError):
    pass


def run(args, timeout=30, check=True):
    """docker <args…>; returns a CompletedProcess."""
    try:
        p = subprocess.run(['docker', *args], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise DockerError(f'docker {" ".join(args[:3])} …: timed out after {timeout} s') from e
    if check and p.returncode != 0:
        raise DockerError(f'docker {" ".join(args[:3])} … failed: {(p.stderr or p.stdout).strip()}')
    return p


def is_running(container):
    p = run(['inspect', '-f', '{{.State.Running}}', container], check=False)
    return p.returncode == 0 and p.stdout.strip() == 'true'


def sh(container, cmd, timeout=30, check=True):
    """bash -c <cmd> inside the container (as its user 1000:1000)."""
    return run(['exec', container, 'bash', '-c', cmd], timeout=timeout, check=check)


def sh_detached(container, cmd):
    """bash -c <cmd> inside the container in the background (docker exec -d): keeps running independently of the backend."""
    run(['exec', '-d', container, 'bash', '-c', cmd])


def pid_alive(container, pidfile):
    """Is the process from <pidfile> inside the container alive? (kill -0)"""
    p = sh(container, f'test -s {pidfile} && kill -0 "$(cat {pidfile})" 2>/dev/null', check=False)
    return p.returncode == 0


def send_signal(container, pidfile, sig='INT'):
    p = sh(container, f'kill -{sig} "$(cat {pidfile})"', check=False)
    return p.returncode == 0
