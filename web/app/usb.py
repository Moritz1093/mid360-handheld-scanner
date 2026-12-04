"""USB stick: detect, mount (exFAT, uid 1000), eject safely.

The server image does not mount anything automatically. Safe eject = sync + umount + remove the device from the
kernel (/sys/block/<disk>/device/delete). After that the stick is gone for the system even if it is still plugged
in. mount() therefore rescans the SCSI hosts once if no stick is found, so a stick that was ejected but never
unplugged can be used again (e.g. export → new recording → export again).
"""
import glob
import json
import logging
import os
import shutil
import subprocess
import time

from . import config

log = logging.getLogger(__name__)
MOUNT = config.STICK_MOUNT
RESCAN_WAIT_S = 5.0


class StickError(RuntimeError):
    pass


def _sudo(args, timeout=60):
    p = subprocess.run(['sudo', '-n', *args], capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise StickError(f'{" ".join(args[:2])}: {(p.stderr or p.stdout).strip()}')
    return p


def detect():
    """First partition on a USB drive, or None."""
    p = subprocess.run(['lsblk', '-J', '-b', '-o', 'NAME,PATH,FSTYPE,LABEL,UUID,SIZE,MOUNTPOINT,TRAN,MODEL'],
                       capture_output=True, text=True, timeout=10)
    if p.returncode != 0:
        return None
    for disk in json.loads(p.stdout).get('blockdevices', []):
        if disk.get('tran') != 'usb':
            continue
        parts = disk.get('children') or []
        part = next((c for c in parts if c.get('fstype')), None)
        if not part:
            return {'disk': disk['name'], 'path': None, 'fstype': None, 'model': disk.get('model'),
                    'size': int(disk.get('size') or 0), 'mounted': False, 'usable': False,
                    'problem': 'No file system found – format the stick as exFAT on a PC'}
        info = {
            'disk': disk['name'], 'path': part['path'], 'fstype': part['fstype'], 'label': part.get('label'),
            'uuid': part.get('uuid'), 'model': (disk.get('model') or '').strip(), 'size': int(part.get('size') or 0),
            'mounted': part.get('mountpoint') == str(MOUNT), 'mountpoint': part.get('mountpoint'),
            'usable': part['fstype'] == 'exfat', 'problem': None,
        }
        if part['fstype'] != 'exfat':
            info['problem'] = f'File system {part["fstype"]} – please use exFAT (bags are larger than 4 GB)'
        if info['mounted']:
            u = shutil.disk_usage(MOUNT)
            info.update(free=u.free, total=u.total)
        return info
    return None


def rescan():
    """Ask all SCSI hosts to look for devices again. Brings back a stick that was removed from the kernel by
    eject() but is still plugged in. Returns detect() after waiting up to RESCAN_WAIT_S."""
    hosts = glob.glob('/sys/class/scsi_host/host*/scan')
    for scan in hosts:
        subprocess.run(['sudo', '-n', 'tee', scan], input='- - -', capture_output=True, text=True, timeout=30)
    log.info('SCSI rescan of %d host(s)', len(hosts))
    deadline = time.monotonic() + RESCAN_WAIT_S
    while True:
        info = detect()
        if info and info.get('path') or time.monotonic() > deadline:
            return info
        time.sleep(0.5)


def mount():
    info = detect() or rescan()
    if not info:
        raise StickError('No USB stick found')
    if not info['usable']:
        raise StickError(info['problem'])
    if info['mounted']:
        return info
    if info.get('mountpoint'):
        raise StickError(f'Stick is already mounted at {info["mountpoint"]}')
    _sudo(['mkdir', '-p', str(MOUNT)])
    _sudo(['mount', '-t', 'exfat', '-o', 'uid=1000,gid=1000,umask=022,noatime', info['path'], str(MOUNT)])
    log.info('Stick %s mounted at %s', info['path'], MOUNT)
    return detect()


def unmount():
    info = detect()
    if info and info['mounted']:
        os.sync()
        for attempt in range(5):           # briefly busy (e.g. a file search)? try a few times
            try:
                _sudo(['umount', str(MOUNT)])
                break
            except StickError as e:
                if 'busy' not in str(e) or attempt == 4:
                    raise StickError('Stick is still in use and cannot be unmounted') from e
                time.sleep(1)
        log.info('Stick unmounted')


def remount():
    """Unmount and mount again: drops the page cache of the stick so the verification really reads from the
    stick and not from RAM."""
    unmount()
    return mount()


def eject():
    info = detect()
    if not info:
        return
    unmount()
    # Remove the device from the kernel (cache flushed, the stick can be pulled safely)
    subprocess.run(['sudo', '-n', 'tee', f'/sys/block/{info["disk"]}/device/delete'],
                   input='1', capture_output=True, text=True, timeout=30)
    log.info('Stick %s ejected safely', info['disk'])
