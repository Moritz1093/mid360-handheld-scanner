"""Scanner control: container, driver, recording, watchdog, scans, stick, recovery, shutdown.

All changing actions run under one lock (one action at a time). The watchdog thread checks the state
(container/driver/recorder) every WATCHDOG_INTERVAL_S seconds, stops the recording when space runs low
and notices when the recorder is unexpectedly gone. Transfer and recovery run in their own threads
(export.py, recover.py) and do not block the recording.
"""
import logging
import shutil
import subprocess
import threading
import time
from datetime import datetime

from . import config, containers, driver, export, naming, recorder, recover, state, storage, usb

log = logging.getLogger(__name__)


def scan_closed(name):
    """Closed cleanly? ROS 1: .bag present, no .active. ROS 2: metadata.yaml present."""
    d = config.BAGS_HOST / name
    st = recover.storage_of(d)
    if st == 'bag':
        return any(d.glob('*.bag')) and not any(d.glob('*.active'))
    if st in ('mcap', 'sqlite3'):
        return (d / 'metadata.yaml').exists()
    return False


class Conflict(RuntimeError):
    """Action does not fit the current state (e.g. switching during a recording) → HTTP 409.
    code: optional identifier so the UI can ask a specific question (e.g. 'space' → "start anyway?")."""

    def __init__(self, msg, code=None):
        super().__init__(msg)
        self.code = code


class Scanner:
    def __init__(self):
        self.lock = threading.RLock()
        self.st = state.load()
        self.snap = {'container': None, 'driver': False, 'recorder': False, 'error': None, 't': 0.0}
        self.rate = {'t': None, 'size': None, 'mb_s': None, 'grew': None}
        self.last_error = None
        self._stop = threading.Event()
        self._thread = None
        self.shutting_down = False
        self.exporter = export.Exporter(is_closed=scan_closed, is_recording=self._is_recording)
        self.recoverer = recover.Recoverer(is_recording=self._is_recording)

    def _is_recording(self, name):
        rec = self.st['recording']
        return bool(rec and rec['name'] == name)

    # ---------------------------------------------------------------- helpers
    def _save(self):
        state.save(self.st)

    def _settings(self, ros):
        return self.st['settings'][str(ros)]

    def _refresh(self):
        try:
            ros = containers.running_ros()
            self.snap = {
                'container': ros,
                'driver': driver.running(ros) if ros else False,
                'recorder': recorder.running(ros) if ros else False,
                'error': None, 't': time.time(),
            }
        except Exception as e:  # noqa: BLE001 – report the state anyway
            self.snap = {'container': None, 'driver': False, 'recorder': False, 'error': str(e), 't': time.time()}
        return self.snap

    def _finish(self, ros, name, reason):
        closed = scan_closed(name)
        self.st['last_scan'] = {
            'name': name, 'ros': ros, 'closed': closed, 'reason': reason,
            'stopped': datetime.now().isoformat(timespec='seconds'),
            'size_bytes': storage.dir_size(config.BAGS_HOST / name),
        }
        self.st['recording'] = None
        self.rate = {'t': None, 'size': None, 'mb_s': None, 'grew': None}
        self._save()
        if not closed:
            self.last_error = f'Recording {name} was not closed cleanly (reindex needed)'
            log.error(self.last_error)

    # ---------------------------------------------------------------- startup
    def startup(self):
        """On backend start: take over the running container or start the last used one,
        find a still running recording, make sure the driver runs. If this fails (e.g. Docker
        not ready yet), the backend keeps running anyway and reports the error in the status."""
        try:
            self._startup()
        except Exception as e:  # noqa: BLE001
            self.last_error = f'Startup failed: {e}'
            log.exception('Startup failed')
        self._thread = threading.Thread(target=self._watchdog, name='watchdog', daemon=True)
        self._thread.start()

    def _startup(self):
        with self.lock:
            ros = containers.running_ros()
            if ros is None:
                ros = self.st['ros']
                log.info('No container running → starting ROS %s (last used)', ros)
                containers.start(ros)
            self.st['ros'] = ros
            rec = self.st['recording']
            if rec:
                if rec['ros'] == ros and recorder.running(ros):
                    log.info('Found running recording: %s', rec['name'])
                else:
                    log.warning('Recording %s was no longer running when the backend restarted', rec['name'])
                    self._finish(rec['ros'], rec['name'], 'ended while the backend was not running')
            if not driver.running(ros):
                driver.start(ros, self._settings(ros)['format'])
            self._save()
            self._refresh()

    def shutdown(self):
        """Backend exits: stop the watchdog. Recording and container deliberately keep running."""
        self._stop.set()

    # ---------------------------------------------------------------- actions
    def set_container(self, ros):
        with self.lock:
            if self.st['recording']:
                raise Conflict('Cannot switch during a recording')
            cur = containers.running_ros()
            if cur != ros:
                if cur:
                    driver.stop(cur)
                    containers.stop(cur)
                containers.start(ros)
            if not driver.running(ros):
                driver.start(ros, self._settings(ros)['format'])
            self.st['ros'] = ros
            self._save()
            return self._refresh()

    def set_settings(self, ros, new):
        with self.lock:
            cur = self._settings(ros)
            merged = {**cur, **{k: v for k, v in new.items() if v is not None}}
            if merged['format'] not in config.FORMATS:
                raise ValueError(f'Format must be one of {list(config.FORMATS)}')
            if merged['storage'] not in config.ROS[ros]['storages']:
                raise ValueError(f'File format for ROS {ros} must be one of {config.ROS[ros]["storages"]}')
            if self.st['recording'] and merged != cur:
                raise Conflict('Settings cannot be changed during a recording')
            restart = merged['format'] != cur['format']
            self.st['settings'][str(ros)] = merged
            self._save()
            if restart and containers.running_ros() == ros:
                driver.start(ros, merged['format'])   # restarts it if it is running
            self._refresh()
            return merged

    def start_recording(self, label='', force=False):
        with self.lock:
            if self.shutting_down:
                raise Conflict('The scanner is shutting down')
            if self.st['recording']:
                raise Conflict('A recording is already running')
            ros = containers.running_ros()
            if not ros:
                raise Conflict('No container is running')
            if not driver.running(ros):
                raise Conflict('The driver is not running')
            s = dict(self._settings(ros))
            p = storage.plan(storage.free_bytes(), storage.expected_rate(ros, s))
            if p['remaining_min'] == 0:
                raise Conflict(f'Not enough space: free space is already at the reserve of {config.RESERVE_BYTES / 1e9:.1f} GB')
            if not p['fits_full_scan'] and not force:
                # If a stick is plugged in and unsaved scans are on the eMMC, transfer (and delete) them first.
                # Without a stick or with force: start with the remaining time.
                stick = usb.detect()
                pending = [x['name'] for x in self.list_scans() if not x['exported']]
                if stick and stick['usable'] and pending:
                    raise Conflict(f'Space is only enough for about {p["remaining_min"]} min. Transfer old scans to the '
                                   f'stick first and delete them from the eMMC ({len(pending)} not saved yet).',
                                   code='space')
            name = naming.unique_name(naming.scan_name(ros, s['format'], label), config.BAGS_HOST)
            cmd = recorder.start(ros, name, s)
            self.st['recording'] = {'name': name, 'ros': ros, 'settings': s, 'cmd': cmd,
                                    'started': time.time()}
            self.last_error = None
            self._save()
            self._refresh()
            return {'name': name, 'plan': p}

    def stop_recording(self, reason='stopped by user'):
        with self.lock:
            rec = self.st['recording']
            if not rec:
                raise Conflict('No recording is running')
            ok = recorder.stop(rec['ros'], rec['name'])
            if not ok:
                self.last_error = 'Recorder did not exit – please check'
                raise RuntimeError(self.last_error)
            self._finish(rec['ros'], rec['name'], reason)
            self._refresh()
            return self.st['last_scan']

    # ---------------------------------------------------------------- Status
    def status(self):
        snap = self.snap
        ros = snap['container'] or self.st['ros']
        s = self._settings(ros)
        disk = storage.plan(storage.free_bytes(), storage.expected_rate(ros, s))
        rec = self.st['recording']
        rec_out = None
        if rec:
            rec_out = {
                'name': rec['name'], 'ros': rec['ros'], 'settings': rec['settings'],
                'elapsed_s': int(time.time() - rec['started']),
                'size_bytes': self.rate['size'], 'rate_mb_s': self.rate['mb_s'],
                'stalled_s': self._stalled_s(),
                'running': snap['recorder'],
            }
        return {
            'container': snap['container'], 'selected_ros': self.st['ros'],
            'driver_running': snap['driver'],
            'settings': s, 'defaults': config.DEFAULTS[ros],
            'recording': rec_out, 'last_scan': self.st['last_scan'],
            'disk': disk, 'error': snap['error'] or self.last_error,
            'checked_at': snap['t'],
            'stick': usb.detect(),
            'export': self.exporter.status(),
            'recover': self.recoverer.status(),
            'shutting_down': self.shutting_down,
        }

    # ---------------------------------------------------------------- scans
    def list_scans(self):
        reg = export.load_registry()
        out = []
        if not config.BAGS_HOST.exists():
            return out
        for d in sorted((p for p in config.BAGS_HOST.iterdir() if p.is_dir()), key=lambda p: p.name, reverse=True):
            name = d.name
            rec = self._is_recording(name)
            out.append({
                'name': name, 'ros': recover.ros_of(name, d), 'storage': recover.storage_of(d),
                'size_bytes': storage.dir_size(d), 'recording': rec,
                'closed': False if rec else scan_closed(name),
                'exported': name in reg, 'exported_at': reg.get(name, {}).get('verified'),
                'mtime': d.stat().st_mtime,
            })
        return out

    def delete_scan(self, name, force=False):
        """Delete from the eMMC – only after a verified copy on the stick, unless force (the UI then asks separately)."""
        d = config.BAGS_HOST / name
        if '/' in name or name.startswith('.') or not d.is_dir():
            raise ValueError(f'Scan {name} does not exist')
        with self.lock:
            if self._is_recording(name):
                raise Conflict('This scan is being recorded right now')
            ex = self.exporter.status()
            if (ex['job'] and ex['job']['name'] == name) or name in ex['queue']:
                raise Conflict('This scan is being transferred right now')
            rj = self.recoverer.status()['job']
            if rj and rj['name'] == name:
                raise Conflict('This scan is being recovered right now')
            if name not in export.load_registry() and not force:
                raise Conflict('No verified copy on the stick yet', code='not_exported')
            size = storage.dir_size(d)
            shutil.rmtree(d)
            log.warning('Scan deleted: %s (%.2f GB, %s)', name, size / 1e9,
                        'verified copy on the stick' if not force else 'WITHOUT verified copy')
            return {'name': name, 'freed_bytes': size}

    def export_scan(self, name, eject=True):
        if self.shutting_down:
            raise Conflict('The scanner is shutting down')
        try:
            self.exporter.enqueue(name, eject=eject)
        except RuntimeError as e:
            raise Conflict(str(e)) from e

    def recover_scan(self, name):
        try:
            self.recoverer.start(name)
        except RuntimeError as e:
            raise Conflict(str(e)) from e

    def eject_stick(self):
        if self.exporter.busy():
            raise Conflict('Transfer running – eject afterwards')
        usb.eject()

    def rescan_stick(self):
        """Look for the stick again (it may have been ejected but not unplugged)."""
        return usb.detect() or usb.rescan()

    # ---------------------------------------------------------------- shutdown
    def poweroff(self, force=False):
        """Stop the recording cleanly, unmount the stick, then power off. If a transfer or recovery is running,
        only with force (the transfer is then cancelled; the .partial folder on the stick stays invalid)."""
        with self.lock:
            if (self.exporter.busy() or self.recoverer.busy()) and not force:
                raise Conflict('Transfer or recovery still running', code='busy')
            self.shutting_down = True
        threading.Thread(target=self._poweroff, name='poweroff', daemon=True).start()

    def _poweroff(self):
        try:
            if self.st['recording']:
                self.stop_recording('stopped on shutdown')
            self.exporter.cancel()
            for _ in range(60):
                if not self.exporter.busy():
                    break
                time.sleep(0.5)
            try:
                usb.unmount()
            except Exception:  # noqa: BLE001
                log.exception('Unmounting the stick on shutdown failed')
            log.warning('Scanner is powering off')
            time.sleep(1)
            subprocess.run(['sudo', '-n', 'systemctl', 'poweroff'], timeout=30)
        except Exception as e:  # noqa: BLE001
            self.shutting_down = False
            self.last_error = f'Shutdown failed: {e}'
            log.exception('Shutdown failed')

    # ---------------------------------------------------------------- watchdog
    def _stalled_s(self):
        """Seconds without the recording growing, once there are more than STALL_S (otherwise 0)."""
        g = self.rate.get('grew')
        if not self.st['recording'] or g is None:
            return 0
        s = time.monotonic() - g
        return int(s) if s > config.STALL_S else 0

    def _watchdog(self):
        while not self._stop.wait(config.WATCHDOG_INTERVAL_S):
            try:
                self._tick()
            except Exception:  # noqa: BLE001 – the watchdog must never die
                log.exception('Error in watchdog')

    def _tick(self):
        if not self.lock.acquire(timeout=1):
            return                         # an action is running, try next round
        try:
            snap = self._refresh()
            rec = self.st['recording']
            if not rec:
                return
            size = storage.dir_size(config.BAGS_HOST / rec['name'])
            now = time.monotonic()
            if self.rate['t'] is not None and now > self.rate['t']:
                self.rate['mb_s'] = round((size - self.rate['size']) / (now - self.rate['t']) / 1e6, 2)
            if self.rate['size'] is None or size > self.rate['size'] or self.rate['grew'] is None:
                self.rate['grew'] = now
            self.rate.update(t=now, size=size)
            stalled = self._stalled_s()
            if stalled and not self.rate.get('warned'):
                self.rate['warned'] = True
                log.error('Recording %s: no new data for %d s', rec['name'], stalled)
            elif not stalled and self.rate.get('warned'):
                self.rate['warned'] = False
                log.info('Recording %s: data is coming in again', rec['name'])
            if not snap['recorder']:
                log.error('Recorder for %s exited unexpectedly', rec['name'])
                self._finish(rec['ros'], rec['name'], 'ended unexpectedly')
            elif storage.free_bytes() < config.RESERVE_BYTES:
                log.warning('Free space below the reserve → stopping the recording')
                self.stop_recording(f'stopped automatically: reserve of {config.RESERVE_BYTES / 1e9:.1f} GB reached')
        finally:
            self.lock.release()
