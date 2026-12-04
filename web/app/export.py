"""Transfer to the stick in the background: copy → read back from the stick and compare SHA-256 →
write SHA256SUMS → (at the end of the queue) eject safely.

- Files are copied to scans/<name>.partial/ and only renamed to scans/<name>/ after the verification passed.
  A folder without .partial on the stick is therefore always fully verified.
- Before reading back, the stick is unmounted and mounted again (otherwise the check would read from the RAM cache).
- Verified copies are listed in ~/scanner/state/exports.json → only then may a scan be deleted from the eMMC.
- A recording may run in the meantime (only the recording that is currently running is not transferred).
"""
import hashlib
import json
import logging
import os
import shutil
import threading
import time
from datetime import datetime

from . import config, usb

log = logging.getLogger(__name__)


def load_registry():
    try:
        with open(config.EXPORTS_FILE) as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save_registry(reg):
    config.EXPORTS_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = config.EXPORTS_FILE.with_suffix('.tmp')
    with open(tmp, 'w') as f:
        json.dump(reg, f, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, config.EXPORTS_FILE)


def _files(src_dir):
    return sorted(p for p in src_dir.iterdir() if p.is_file())


def _sha256(path, cancel, progress):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while chunk := f.read(config.COPY_CHUNK):
            if cancel.is_set():
                raise InterruptedError
            h.update(chunk)
            progress(len(chunk))
    return h.hexdigest()


class Cancelled(Exception):
    pass


class Exporter:
    def __init__(self, is_closed, is_recording):
        self._is_closed = is_closed          # (name) → bool: bag closed cleanly?
        self._is_recording = is_recording    # (name) → bool: is this recording running right now?
        self.lock = threading.Lock()
        self.queue = []                      # names still waiting
        self.job = None                      # running job (dict)
        self.history = []                    # finished jobs (newest first, max. 20)
        self.eject_after = True
        self._cancel = threading.Event()
        self._thread = None
        self._seq = 0

    # ------------------------------------------------------------ public
    def enqueue(self, name, eject=True):
        src = config.BAGS_HOST / name
        if not src.is_dir():
            raise ValueError(f'Scan {name} does not exist')
        if self._is_recording(name):
            raise RuntimeError('This scan is being recorded right now')
        if not self._is_closed(name):
            raise RuntimeError('Scan was not closed cleanly – recover it first (reindex)')
        if name in load_registry():
            raise RuntimeError('This scan is already on the stick (verified)')
        info = usb.detect() or usb.rescan()     # ejected but still plugged in → bring it back
        if not info:
            raise RuntimeError('No USB stick found')
        if not info['usable']:
            raise RuntimeError(info['problem'])
        with self.lock:
            if name in self.queue or (self.job and self.job['name'] == name):
                raise RuntimeError('This scan is already in the queue')
            self.queue.append(name)
            self.eject_after = eject
            if not (self._thread and self._thread.is_alive()):
                self._cancel.clear()
                self._thread = threading.Thread(target=self._worker, name='export', daemon=True)
                self._thread.start()
        log.info('Transfer queued: %s', name)

    def cancel(self):
        with self.lock:
            self.queue.clear()
        self._cancel.set()

    def busy(self):
        return bool(self.job) or bool(self.queue)

    def status(self):
        with self.lock:
            job = dict(self.job) if self.job else None
            return {'job': job, 'queue': list(self.queue), 'history': list(self.history[:5])}

    # ------------------------------------------------------------ worker
    def _worker(self):
        while True:
            with self.lock:
                if not self.queue:
                    self.job = None
                    break
                name = self.queue.pop(0)
                self._seq += 1
                self.job = {'id': self._seq, 'name': name, 'phase': 'prepare', 'done_bytes': 0,
                            'total_bytes': 0, 'started': time.time(), 'ok': None, 'error': None}
            try:
                self._export(name)
                self._finish(ok=True)
            except (Cancelled, InterruptedError):
                self._finish(ok=False, error='cancelled')
            except Exception as e:  # noqa: BLE001
                log.exception('Transfer %s failed', name)
                self._finish(ok=False, error=str(e))
        # Queue empty → eject the stick safely (also after errors: then it is at least cleanly unmounted)
        if self.eject_after and not self._cancel.is_set():
            try:
                usb.eject()
                with self.lock:
                    if self.history:
                        self.history[0]['ejected'] = True
            except Exception:  # noqa: BLE001
                log.exception('Eject failed')

    def _finish(self, ok, error=None):
        with self.lock:
            j = self.job
            j.update(ok=ok, error=error, phase='done' if ok else 'error', finished=time.time())
            self.history.insert(0, j)
            del self.history[20:]
            self.job = None
        log.info('Transfer %s: %s', j['name'], 'ok' if ok else error)

    def _phase(self, phase, total=None):
        with self.lock:
            self.job['phase'] = phase
            self.job['done_bytes'] = 0
            if total is not None:
                self.job['total_bytes'] = total

    def _progress(self, n):
        self.job['done_bytes'] += n          # only this thread writes; reading in status() is harmless

    def _export(self, name):
        src = config.BAGS_HOST / name
        files = _files(src)
        total = sum(f.stat().st_size for f in files)
        info = usb.mount()
        root = config.STICK_MOUNT / config.STICK_SUBDIR
        final = root / name
        partial = root / f'{name}.partial'
        if final.exists():
            raise RuntimeError(f'scans/{name} already exists on the stick')
        if info['free'] < total + config.STICK_MARGIN_BYTES:
            raise RuntimeError(f'Stick too full: {info["free"] / 1e9:.1f} GB free, '
                               f'{(total + config.STICK_MARGIN_BYTES) / 1e9:.1f} GB needed')
        if partial.exists():
            shutil.rmtree(partial)           # leftover of a cancelled attempt
        partial.mkdir(parents=True)

        # 1. copy; the checksum of the original is computed on the way (one read pass on the eMMC)
        self._phase('copy', total)
        src_sums = {}
        for f in files:
            src_sums[f.name] = self._copy(f, partial / f.name)
        os.sync()

        # 2. remount the stick (cache gone), read the copy from the stick and compare
        self._phase('verify', total)
        usb.remount()
        for f in files:
            got = _sha256(partial / f.name, self._cancel, self._progress)
            if got != src_sums[f.name]:
                raise RuntimeError(f'Checksum mismatch: {f.name} – the copy is corrupt')

        # 3. write SHA256SUMS, rename → from now on the folder counts as verified
        self._phase('finish')
        with open(partial / 'SHA256SUMS', 'w') as fh:
            fh.writelines(f'{h}  {n}\n' for n, h in sorted(src_sums.items()))
            fh.flush()
            os.fsync(fh.fileno())
        partial.rename(final)
        os.sync()
        reg = load_registry()
        reg[name] = {'verified': datetime.now().isoformat(timespec='seconds'), 'bytes': total,
                     'stick_uuid': info.get('uuid'), 'stick_model': info.get('model'), 'sha256': src_sums}
        _save_registry(reg)

    def _copy(self, src, dst):
        h = hashlib.sha256()
        since_sync = 0
        with open(src, 'rb') as fi, open(dst, 'wb') as fo:
            while chunk := fi.read(config.COPY_CHUNK):
                if self._cancel.is_set():
                    raise Cancelled
                h.update(chunk)
                fo.write(chunk)
                since_sync += len(chunk)
                if since_sync >= config.COPY_FSYNC_EVERY:
                    fo.flush()
                    os.fsync(fo.fileno())
                    since_sync = 0
                self._progress(len(chunk))
            fo.flush()
            os.fsync(fo.fileno())
        return h.hexdigest()
