"""Web interface backend: API + phone UI from web/static/.

Start (on the VIM3, in ~/scanner/web; normally as the service scanner-web):
    .venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8080
Test:
    curl -s localhost:8080/api/status | python3 -m json.tool
"""
import logging
import logging.handlers
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import config, sensors
from .docker_cmd import DockerError
from .scanner import Conflict, Scanner


def _setup_logging():
    config.LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(config.LOG_FILE, maxBytes=1_000_000, backupCount=3)
    h.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s: %(message)s'))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(h)


_setup_logging()
log = logging.getLogger('scanner-web')
scanner = Scanner()


@asynccontextmanager
async def lifespan(_app):
    await run_in_threadpool(scanner.startup)
    log.info('Backend started')
    yield
    scanner.shutdown()
    log.info('Backend stopped (recording/container keep running)')


app = FastAPI(title='MID360 Scanner', lifespan=lifespan)


@app.middleware('http')
async def no_stale_cache(request, call_next):
    """Without cache headers the phone browser keeps CSS/JS as it likes (old UI despite reloading).
    Page: always revalidate (ETag → mostly 304, cheap). API: never cache."""
    resp = await call_next(request)
    resp.headers['Cache-Control'] = 'no-store' if request.url.path.startswith('/api/') else 'no-cache'
    return resp


def _call(fn, *args):
    """Translate control errors into matching HTTP responses."""
    try:
        return fn(*args)
    except Conflict as e:
        # with code: {"message", "code"} → the UI can ask a specific question
        raise HTTPException(409, {'message': str(e), 'code': e.code} if e.code else str(e)) from e
    except ValueError as e:
        raise HTTPException(422, str(e)) from e
    except (RuntimeError, DockerError) as e:
        log.exception('Action failed')
        raise HTTPException(500, str(e)) from e


class ContainerReq(BaseModel):
    ros: Literal[1, 2]


class SettingsReq(BaseModel):
    ros: Optional[Literal[1, 2]] = None          # default: currently selected container
    format: Optional[Literal['custom', 'pc2']] = None
    compression: Optional[bool] = None
    storage: Optional[Literal['mcap', 'sqlite3', 'bag']] = None


class RecordReq(BaseModel):
    name: str = Field('', max_length=64)
    force: bool = False                          # start even if there is not enough space for 30 min


class ExportReq(BaseModel):
    eject: bool = True                           # eject safely after the queue


class ForceReq(BaseModel):
    force: bool = False


# FastAPI runs plain def routes in the thread pool → blocking docker calls are fine here
@app.get('/api/status')
def get_status():
    return _call(scanner.status)


@app.post('/api/container')
def post_container(req: ContainerReq):
    return _call(scanner.set_container, req.ros)


@app.post('/api/settings')
def post_settings(req: SettingsReq):
    ros = req.ros or scanner.st['ros']
    return _call(scanner.set_settings, ros, req.model_dump(exclude={'ros'}))


@app.get('/api/sensors')
def get_sensors(force: bool = False):
    ros = scanner.snap['container']
    if not ros:
        raise HTTPException(409, 'No container is running')
    if not scanner.snap['driver']:
        raise HTTPException(409, 'The driver is not running')
    return _call(sensors.measure, ros, force)


@app.post('/api/record/start')
def post_record_start(req: RecordReq):
    return _call(scanner.start_recording, req.name, req.force)


STOP_REASONS = {'user': 'stopped by user', 'shutdown': 'stopped on shutdown'}


@app.post('/api/record/stop')
def post_record_stop(source: Literal['user', 'shutdown'] = 'user'):
    return _call(scanner.stop_recording, STOP_REASONS[source])


@app.get('/api/scans')
def get_scans():
    return _call(scanner.list_scans)


@app.post('/api/scans/{name}/export')
def post_export(name: str, req: ExportReq = ExportReq()):
    _call(scanner.export_scan, name, req.eject)
    return {'queued': name}


@app.post('/api/scans/{name}/recover')
def post_recover(name: str):
    _call(scanner.recover_scan, name)
    return {'started': name}


@app.delete('/api/scans/{name}')
def delete_scan(name: str, force: bool = False):
    return _call(scanner.delete_scan, name, force)


@app.post('/api/stick/eject')
def post_eject():
    _call(scanner.eject_stick)
    return {'ejected': True}


@app.post('/api/stick/rescan')
def post_rescan():
    """Look for the stick again (ejected but still plugged in)."""
    return {'stick': _call(scanner.rescan_stick)}


@app.post('/api/shutdown')
def post_shutdown(req: ForceReq = ForceReq()):
    _call(scanner.poweroff, req.force)
    return {'shutting_down': True}


@app.get('/api/options')
def get_options():
    """Selectable options per ROS version, defaults and measured data rates (for the recommendation popup).
    rate_mb_s is the measured value without margin; the space check adds RATE_SAFETY on top."""
    out = {}
    for ros, info in config.ROS.items():
        combos = [
            {'storage': st, 'format': fmt, 'compression': comp, 'rate_mb_s': config.RATES_MB_S[(ros, st, fmt, comp)]}
            for st in info['storages'] for fmt in config.FORMATS for comp in (True, False)
        ]
        out[str(ros)] = {'storages': info['storages'], 'formats': list(config.FORMATS),
                         'compression_name': info['compression_name'],
                         'defaults': config.DEFAULTS[ros], 'combos': combos}
    return {'ros': out, 'scan_minutes': config.SCAN_MINUTES, 'rate_safety': config.RATE_SAFETY,
            'reserve_bytes': config.RESERVE_BYTES, 'expected_hz': config.EXPECTED_HZ}


# UI (mount after the API routes, otherwise it hides /api/…)
app.mount('/', StaticFiles(directory=Path(__file__).resolve().parents[1] / 'static', html=True), name='static')
