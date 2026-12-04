"""Recovery of interrupted recordings (reindex) in the background.

Runs in a short-lived tool container `scanner-reindex` (docker run --rm, --network none, 1000:1000) with the image
of the matching ROS version. So recovery works regardless of whether ROS 1 or ROS 2 is running; the tool container
has no network and does not touch LiDAR/DDS (the rule "only one scanner container" still holds).

- ROS 1: `rosbag reindex --output-dir` writes a repaired copy (the original stays untouched; needs as much free
  space as the file size). Then: copy → <name>.bag, the original *.bag.active is deleted.
- ROS 2: `ros2 bag reindex -s <storage>` only rewrites metadata.yaml (no extra space).
"""
import logging
import shutil
import subprocess
import threading
import time

from . import config

log = logging.getLogger(__name__)
TOOL = 'scanner-reindex'


def storage_of(d):
    if any(d.glob('*.bag.active')) or any(d.glob('*.bag')):
        return 'bag'
    if any(d.glob('*.mcap')):
        return 'mcap'
    if any(d.glob('*.db3')):
        return 'sqlite3'
    return None


def ros_of(name, d):
    st = storage_of(d)
    if st == 'bag':
        return 1
    if st in ('mcap', 'sqlite3'):
        return 2
    return None


def _tool(ros, cmd, timeout):
    info = config.ROS[ros]
    image = {1: 'scanner-ros1:noetic', 2: 'scanner-ros2:humble'}[ros]
    args = ['docker', 'run', '--rm', '--name', TOOL, '--network', 'none', '--user', '1000:1000',
            '-e', 'HOME=/tmp', '-v', f'{config.BAGS_HOST}:{config.BAGS_CONT}', '--entrypoint', 'bash',
            image, '-c', f'{info["src"]} && {cmd}']
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError(f'reindex failed: {(p.stderr or p.stdout).strip()[-400:]}')
    return p.stdout


class Recoverer:
    def __init__(self, is_recording):
        self._is_recording = is_recording
        self.lock = threading.Lock()
        self.job = None
        self.history = []

    def busy(self):
        return self.job is not None

    def status(self):
        with self.lock:
            return {'job': dict(self.job) if self.job else None, 'history': list(self.history[:5])}

    def start(self, name):
        d = config.BAGS_HOST / name
        if not d.is_dir():
            raise ValueError(f'Scan {name} does not exist')
        if self._is_recording(name):
            raise RuntimeError('This scan is being recorded right now')
        ros = ros_of(name, d)
        if not ros:
            raise RuntimeError('No bag file found in the folder')
        if ros == 1:
            active = sorted(d.glob('*.bag.active'))
            if not active:
                raise RuntimeError('Nothing to recover (no .bag.active)')
            need = sum(a.stat().st_size for a in active)
            if shutil.disk_usage(d).free - need < config.RESERVE_BYTES:
                raise RuntimeError(f'Not enough space for the recovery: needs {need / 1e9:.1f} GB extra')
        with self.lock:
            if self.job:
                raise RuntimeError('A recovery is already running')
            self.job = {'name': name, 'ros': ros, 'started': time.time(), 'ok': None, 'error': None}
        threading.Thread(target=self._run, args=(name, d, ros), name='recover', daemon=True).start()

    def _run(self, name, d, ros):
        try:
            if ros == 1:
                for active in sorted(d.glob('*.bag.active')):
                    tmp = d / '.reindex'
                    shutil.rmtree(tmp, ignore_errors=True)
                    tmp.mkdir()
                    rel = f'{config.BAGS_CONT}/{name}'
                    _tool(1, f'rosbag reindex -q --output-dir {rel}/.reindex {rel}/{active.name}', timeout=3600)
                    fixed = tmp / active.name
                    if not fixed.exists():
                        raise RuntimeError('reindex did not write a file')
                    target = d / active.name[:-len('.active')]          # x.bag.active → x.bag
                    fixed.rename(target)
                    active.unlink()
                    tmp.rmdir()
            else:
                st = storage_of(d)
                _tool(2, f'ros2 bag reindex -s {st} {config.BAGS_CONT}/{name}', timeout=3600)
            ok, err = True, None
        except Exception as e:  # noqa: BLE001
            log.exception('Recovery %s failed', name)
            ok, err = False, str(e)
        with self.lock:
            j = self.job
            j.update(ok=ok, error=err, finished=time.time())
            self.history.insert(0, j)
            del self.history[20:]
            self.job = None
        log.info('Recovery %s: %s', name, 'ok' if ok else err)
