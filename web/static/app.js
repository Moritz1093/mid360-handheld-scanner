'use strict';
// Phone UI of the scanner. No framework, no internet needed (also works on the scanner's hotspot).
// All URLs are relative → independent of the VIM3's IP address.

const $ = (id) => document.getElementById(id);
const POLL_MS = 2000;
const SENSOR_AUTO_MS = 20000;

let ST = null;            // last /api/status
let STAT_AT = 0;          // when ST arrived (for the local timer)
let OPT = null;           // /api/options
let SENS = null;          // last sensor measurement, 'measuring' or null
let sensorAt = 0;
let fails = 0;
let busy = false;
let SCANS = [];           // /api/scans
let scansAt = 0;
let seenJobs = null;      // transfers already reported (null = not initialised yet)
let offSince = null;      // shutdown: since when the connection is gone

const FMT = { custom: 'CustomMsg', pc2: 'PointCloud2' };

// Recommendations (defaults for ROS 1 / ROS 2)
const REASONS = {
  2: {
    title: 'Recommended for ROS 2: CustomMsg + compression (zstd) + mcap',
    points: [
      'Direct input for FAST-LIO2 and Point-LIO',
      'Can be converted to PointCloud2 without loss',
      'The message definition is stored in the bag: viewing and converting work without the Livox package',
      'mcap is the default in Jazzy and needs about half the CPU of sqlite3 while recording',
      'Crash test: only the last 0.33 s were missing',
    ],
  },
  1: {
    title: 'Recommended for ROS 1: CustomMsg + compression (lz4)',
    points: [
      'Smallest ROS 1 format',
      'Direct input for FAST-LIO2 and Point-LIO, can be converted to PointCloud2 without loss',
      'lz4 costs hardly any CPU (about 2 % of one core)',
      'Crash test: nothing was missing after rosbag reindex',
    ],
  },
};
const NOTES = [
  'PointCloud2: standard type, RViz & co. show it without the Livox package – but it needs more space.',
  'For playback (bag play) and FAST-LIO the processing PC needs the message package of livox_ros_driver2.',
  'Without compression: slightly less CPU, but much more space.',
];
const NOTES_ROS2 = ['sqlite3: Humble default; smallest with zstd for PointCloud2, but needs more CPU.'];

// ------------------------------------------------------------------ helpers
async function api(method, path, body) {
  const r = await fetch('api/' + path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
    cache: 'no-store',
  });
  let data = null;
  try { data = await r.json(); } catch (e) { /* empty */ }
  if (!r.ok) {
    const d = data && data.detail;
    const msg = typeof d === 'string' ? d : (d && d.message) ? d.message : (d ? JSON.stringify(d) : `Error ${r.status}`);
    const err = new Error(msg);
    err.code = d && d.code;            // e.g. 'space', 'not_exported', 'busy' → ask a specific question
    throw err;
  }
  return data;
}

const num = (x, digits = 1) => x.toFixed(digits);
const gb = (bytes) => `${num(bytes / 1e9)} GB`;
const mb = (bytes) => (bytes >= 1e9 ? gb(bytes) : `${Math.round(bytes / 1e6)} MB`);
const pad = (n) => String(n).padStart(2, '0');
function hms(s) {
  s = Math.max(0, Math.floor(s));
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
  return h ? `${h}:${pad(m)}:${pad(sec)}` : `${pad(m)}:${pad(sec)}`;
}
function minutes(m) {
  if (m == null) return '–';
  return m >= 120 ? `${Math.floor(m / 60)} h ${pad(m % 60)} min` : `${m} min`;
}
function comboLabel(c, ros) {
  const comp = c.compression ? OPT.ros[ros].compression_name : 'none';
  return ros === 2 ? `${FMT[c.format]} · ${comp} · ${c.storage}` : `${FMT[c.format]} · ${comp}`;
}
const same = (a, b) => a.format === b.format && !!a.compression === !!b.compression && a.storage === b.storage;
function rate(ros, s) {
  const c = OPT.ros[ros].combos.find((x) => same(x, s));
  return c ? c.rate_mb_s : null;
}
const per30 = (r) => r * 1e6 * OPT.scan_minutes * 60;   // bytes per scan (measured value, without margin)

// same as naming.clean_label in the backend
function cleanLabel(t) {
  return (t || '').trim().toLowerCase()
    .replace(/ä/g, 'ae').replace(/ö/g, 'oe').replace(/ü/g, 'ue').replace(/ß/g, 'ss')
    .replace(/\s+/g, '-').replace(/[^a-z0-9_-]/g, '').replace(/-{2,}/g, '-')
    .replace(/^[-_]+|[-_]+$/g, '').slice(0, 32);
}
function namePreview(ros, fmt, label) {
  const d = new Date();
  const stamp = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}_${pad(d.getHours())}${pad(d.getMinutes())}`;
  const lab = cleanLabel(label);
  return [stamp, `ros${ros}`, fmt].concat(lab ? [lab] : []).join('_');
}

function toast(msg, ms = 3500) {
  const t = $('toast');
  t.textContent = msg;
  t.hidden = false;
  clearTimeout(toast.h);
  toast.h = setTimeout(() => { t.hidden = true; }, ms);
}

function confirmDlg(text, okLabel = 'OK') {
  return new Promise((resolve) => {
    const d = $('dlg-confirm');
    $('confirm-text').textContent = text;
    $('confirm-yes').textContent = okLabel;
    d.returnValue = '';
    d.addEventListener('close', () => resolve(d.returnValue === 'yes'), { once: true });
    d.showModal();
  });
}

async function action(fn, busyText) {
  if (busy) return;
  busy = true;
  render();                                   // lock the buttons immediately
  if (busyText) toast(busyText, 30000);
  try {
    await fn();
  } catch (e) {
    toast(`⚠ ${e.message}`, 6000);
  } finally {
    busy = false;
    await poll();
  }
}

// ------------------------------------------------------------------ display
function setSeg(id, value, disabled, recommended) {
  for (const b of $(id).querySelectorAll('button')) {
    b.classList.toggle('on', b.dataset.val === String(value));
    b.disabled = disabled;
    const base = b.dataset.label || (b.dataset.label = b.textContent);
    const rec = recommended !== undefined && b.dataset.val === String(recommended);
    b.innerHTML = rec ? `${base}<span class="rec-badge">recommended</span>` : base;
  }
}

function renderSensors() {
  for (const key of ['lidar', 'imu']) {
    const el = $(`s-${key}`);
    const val = el.querySelector('.val');
    el.classList.remove('ok', 'bad');
    if (SENS === 'measuring') { val.textContent = 'measuring …'; continue; }
    if (!SENS || !SENS[key]) { val.textContent = '–'; continue; }
    const s = SENS[key];
    val.textContent = `${num(s.hz)} Hz ${s.ok ? '✓' : '✗'}`;
    el.classList.add(s.ok ? 'ok' : 'bad');
  }
}

function render() {
  if (!ST || !OPT) return;
  const ros = ST.container || ST.selected_ros;
  const rec = ST.recording;
  const s = ST.settings;
  const def = ST.defaults;
  const lock = !!rec || busy;

  $('banner').hidden = !ST.error;
  $('banner').textContent = ST.error ? `⚠ ${ST.error}` : '';

  // Scanner
  setSeg('seg-ros', ros, lock);
  $('driver-line').textContent = !ST.container ? 'No container running'
    : ST.driver_running ? `ROS ${ST.container} running · driver active` : `ROS ${ST.container} running · driver stopped`;
  $('btn-sensors').disabled = !ST.container || !ST.driver_running || SENS === 'measuring';
  renderSensors();

  // Settings
  setSeg('seg-format', s.format, lock, def.format);
  $('seg-comp').querySelector('[data-val=true]').dataset.label = `on (${OPT.ros[ros].compression_name})`;
  setSeg('seg-comp', s.compression, lock, def.compression);
  $('storage-block').hidden = ros !== 2;
  if (ros === 2) setSeg('seg-storage', s.storage, lock, def.storage);
  const dev = $('deviation');
  const rCur = rate(ros, s), rDef = rate(ros, def);
  if (!same(s, def) && rCur && rDef) {
    dev.hidden = false;
    dev.textContent = `Differs from the default: ${gb(per30(rCur))} instead of ${gb(per30(rDef))} per 30 min.`;
  } else {
    dev.hidden = true;
  }

  // Storage
  const d = ST.disk;
  const usable = Math.max(0, d.free_bytes - d.reserve_bytes);
  $('disk-free').textContent = gb(d.free_bytes);
  $('disk-min').textContent = `approx. ${minutes(d.remaining_min)}`;
  const bar = $('disk-bar');
  bar.style.width = `${Math.min(100, (usable / d.need_bytes) * 100)}%`;
  bar.classList.toggle('low', !d.fits_full_scan);
  $('disk-need').textContent = `Needed for 30 min: ${gb(d.need_bytes)} (incl. 10 % margin) · reserve ${gb(d.reserve_bytes)}`;
  const w = $('disk-warn');
  if (d.remaining_min === 0) {
    w.hidden = false; w.textContent = 'No space left for a recording. Transfer scans to the stick first.';
  } else if (!d.fits_full_scan) {
    w.hidden = false; w.textContent = `Only approx. ${minutes(d.remaining_min)} possible – the recording stops automatically before the reserve.`;
  } else {
    w.hidden = true;
  }

  // Recording
  $('rec-idle').hidden = !!rec;
  $('rec-run').hidden = !rec;
  if (rec) {
    $('rec-name').textContent = rec.name;
    const cs = rec.settings;
    const parts = [rec.size_bytes != null ? mb(rec.size_bytes) : '–'];
    if (rec.rate_mb_s != null) parts.push(`${num(rec.rate_mb_s, 2)} MB/s`);
    parts.push(`ROS ${rec.ros} · ${comboLabel(cs, rec.ros)}`);
    const info = $('rec-info');
    info.classList.toggle('bad-text', !rec.running || rec.stalled_s > 0);
    info.textContent = !rec.running ? '⚠ Recorder not responding'
      : rec.stalled_s > 0 ? `⚠ No new data for ${rec.stalled_s} s – check LiDAR/cable, stop and restart if needed`
        : parts.join(' · ');
    if (rec.stalled_s > 0) {
      $('banner').hidden = false;
      $('banner').textContent = `⚠ Recording has received no data for ${rec.stalled_s} s`;
    }
    tick();
  } else {
    const ready = ST.container && ST.driver_running && d.remaining_min > 0 && !busy;
    $('btn-start').disabled = !ready;
    $('name-preview').textContent = `Will be saved as: ${namePreview(ros, s.format, $('scan-name').value)}`;
  }

  // Last scan
  const last = ST.last_scan;
  $('card-last').hidden = !last;
  if (last) {
    $('last-name').textContent = last.name;
    const when = last.stopped ? last.stopped.slice(11, 16) : '';
    const state = last.closed ? '<span class="ok-text">✓ closed cleanly</span>'
      : '<span class="bad-text">⚠ not closed cleanly – reindex needed</span>';
    $('last-info').innerHTML = `${state}<br><span class="muted">${mb(last.size_bytes || 0)} · ${when} · ${last.reason}</span>`;
  }

  renderStick();
  renderScans();
  $('btn-off').disabled = busy || ST.shutting_down;
}

function renderStick() {
  const st = ST.stick;
  const ex = ST.export;
  const job = ex.job;
  let line;
  if (!st) line = 'No stick found (plugged in after ejecting? tap "Search for stick again")';
  else if (!st.usable) line = `⚠ ${st.problem}`;
  else {
    const size = `${st.model || 'USB stick'}, ${gb(st.size)}`;
    line = st.mounted ? `${size} · mounted · ${gb(st.free)} free` : `${size} · ready`;
  }
  $('stick-line').textContent = line;

  $('export-run').hidden = !job;
  if (job) {
    const pct = job.total_bytes ? (job.done_bytes / job.total_bytes) * 100 : 0;
    $('export-name').textContent = job.name;
    $('export-bar').style.width = `${Math.min(100, pct)}%`;
    const phase = { prepare: 'Preparing', copy: 'Copying', verify: 'Verifying (reading back from the stick)', finish: 'Finishing' }[job.phase] || job.phase;
    const q = ex.queue.length ? ` · ${ex.queue.length} more queued` : '';
    $('export-info').textContent = `${phase} · ${Math.round(pct)} % of ${mb(job.total_bytes)}${q}`;
  }
  const last = ex.history[0];
  const lastEl = $('export-last');
  lastEl.hidden = !last || !!job;
  if (last && !job) {
    lastEl.classList.toggle('warn', !last.ok);
    lastEl.textContent = last.ok
      ? `✓ ${last.name}: verified on the stick${last.ejected && !st ? ' – stick ejected, it can be unplugged' : ''}`
      : `⚠ ${last.name}: transfer failed – ${last.error}`;
  }
  $('btn-eject').hidden = !(st && st.mounted) || !!job;
  $('btn-rescan').hidden = !!st || !!job;

  // Tab "Stick & scans": running transfer in %, otherwise the number of unsaved scans
  const badge = $('tab-badge');
  const pending = SCANS.filter((s) => !s.recording && !s.exported).length;
  badge.classList.toggle('run', !!job);
  if (job) {
    badge.hidden = false;
    badge.textContent = `${Math.round(job.total_bytes ? (job.done_bytes / job.total_bytes) * 100 : 0)} %`;
  } else {
    badge.hidden = pending === 0;
    badge.textContent = String(pending);
  }
}

// ------------------------------------------------------------------ views (tabs at the top)
function showView(v) {
  const view = v === 'stick' ? 'stick' : 'rec';
  $('view-rec').hidden = view !== 'rec';
  $('view-stick').hidden = view !== 'stick';
  $('tab-rec').classList.toggle('on', view === 'rec');
  $('tab-stick').classList.toggle('on', view === 'stick');
  if (location.hash !== `#${view}`) history.replaceState(null, '', `#${view}`);
  window.scrollTo(0, 0);
}
document.querySelector('.tabs').addEventListener('click', (ev) => {
  const b = ev.target.closest('button[data-view]');
  if (b) showView(b.dataset.view);
});
window.addEventListener('hashchange', () => showView(location.hash.slice(1)));
showView(location.hash.slice(1));

function scanBadges(s) {
  const b = [];
  if (s.recording) b.push('<span class="badge run">● recording</span>');
  else if (s.closed) b.push('<span class="badge ok">✓ closed</span>');
  else b.push('<span class="badge bad">⚠ interrupted – recover</span>');
  if (s.exported) b.push('<span class="badge ok">💾 verified on stick</span>');
  else if (!s.recording) b.push('<span class="badge">not saved</span>');
  return b.join('');
}

function renderScans() {
  const list = $('scans');
  $('scans-empty').hidden = SCANS.length > 0;
  const ex = ST.export;
  const inExport = (n) => (ex.job && ex.job.name === n) || ex.queue.includes(n);
  const rj = ST.recover.job;
  list.innerHTML = SCANS.map((s) => {
    const acts = [];
    if (!s.recording) {
      if (!s.closed) {
        acts.push(rj && rj.name === s.name ? '<button class="small" disabled>Recovering …</button>'
          : `<button class="small" data-act="recover" data-name="${s.name}" ${rj ? 'disabled' : ''}>Recover (reindex)</button>`);
      } else if (!s.exported) {
        acts.push(inExport(s.name) ? '<button class="small" disabled>Transferring …</button>'
          : `<button class="small" data-act="export" data-name="${s.name}" ${ST.stick && !ST.stick.usable ? 'disabled' : ''}>To stick</button>`);
      }
      if (!inExport(s.name) && !(rj && rj.name === s.name)) {
        acts.push(`<button class="small ${s.exported ? '' : 'danger'}" data-act="delete" data-name="${s.name}">Delete</button>`);
      }
    }
    const kind = s.ros ? `ROS ${s.ros} · ${s.storage}` : '';
    return `<li><div class="nm">${s.name}</div><p class="meta">${mb(s.size_bytes)} · ${kind}</p>`
      + `<div class="badges">${scanBadges(s)}</div><div class="acts">${acts.join('')}</div></li>`;
  }).join('');
}

// local one-second tick for the recording time (between two status polls)
function tick() {
  if (!ST || !ST.recording) return;
  const el = ST.recording.elapsed_s + (Date.now() - STAT_AT) / 1000;
  $('rec-time').textContent = hms(el);
  $('rec-bar').style.width = `${Math.min(100, (el / (OPT.scan_minutes * 60)) * 100)}%`;
}

// ------------------------------------------------------------------ fetching data
async function poll() {
  try {
    ST = await api('GET', 'status');
    STAT_AT = Date.now();
    fails = 0;
    $('conn').classList.remove('off');
    if (Date.now() - scansAt > 4000 || busy) { SCANS = await api('GET', 'scans'); scansAt = Date.now(); }
  } catch (e) {
    fails += 1;
    if (offSince !== null) { offTick(); return; }
    if (fails >= 2) {
      $('conn').classList.add('off');
      $('banner').hidden = false;
      $('banner').textContent = '⚠ No connection to the scanner';
    }
    return;
  }
  render();
  checkFinishedExports();
  const idle = ST.container && ST.driver_running && !ST.recording && !busy;
  if (idle && SENS !== 'measuring' && Date.now() - sensorAt > SENSOR_AUTO_MS) loadSensors(false);
}

// New finished transfer? → on success ask "Delete from the eMMC?" (never delete automatically)
async function checkFinishedExports() {
  const hist = ST.export.history;
  const key = (j) => `${j.name}@${j.finished}`;
  if (seenJobs === null) { seenJobs = new Set(hist.map(key)); return; }   // do not ask anything on page load
  for (const j of hist.slice().reverse()) {
    if (seenJobs.has(key(j))) continue;
    seenJobs.add(key(j));
    if (!j.ok) { toast(`⚠ Transfer ${j.name}: ${j.error}`, 8000); continue; }
    if (document.querySelector('dialog[open]')) continue;            // never two dialogs on top of each other
    const yes = await confirmDlg(`✓ ${j.name} is on the stick and verified (SHA-256).`
      + `${j.ejected ? ' The stick has been ejected.' : ''}\n\nDelete it from the eMMC?`, 'Delete');
    if (yes) action(async () => {
      const r = await api('DELETE', `scans/${encodeURIComponent(j.name)}`);
      toast(`Deleted – ${gb(r.freed_bytes)} freed`);
    });
  }
}

function offTick() {
  // Connection gone = backend has stopped; the system needs a few more seconds to power off
  if (!offSince) offSince = Date.now();
  const left = Math.max(0, 20 - Math.round((Date.now() - offSince) / 1000));
  $('off-text').textContent = left > 0 ? `Please wait approx. ${left} s …`
    : 'Powered off. You can disconnect the power now.';
}

async function loadSensors(force) {
  if (SENS === 'measuring') return;
  SENS = 'measuring';
  sensorAt = Date.now();
  renderSensors();
  try {
    SENS = await api('GET', `sensors${force ? '?force=true' : ''}`);
  } catch (e) {
    SENS = null;
    toast(`Sensors: ${e.message}`);
  }
  sensorAt = Date.now();
  render();
}

function resetSensors() { SENS = null; sensorAt = 0; renderSensors(); }

// ------------------------------------------------------------------ controls
$('seg-ros').addEventListener('click', (ev) => {
  const b = ev.target.closest('button');
  if (!b || b.disabled || !ST) return;
  const ros = Number(b.dataset.val);
  if (ros === ST.container) return;
  action(async () => {
    await api('POST', 'container', { ros });
    resetSensors();
    toast(`ROS ${ros} running`);
  }, `Switching to ROS ${ros} … (approx. 10 s)`);
});

function settingHandler(id, key, parse) {
  $(id).addEventListener('click', (ev) => {
    const b = ev.target.closest('button');
    if (!b || b.disabled || !ST) return;
    const val = parse(b.dataset.val);
    if (ST.settings[key] === val) return;
    action(async () => {
      await api('POST', 'settings', { ros: ST.container || ST.selected_ros, [key]: val });
      if (key === 'format') { resetSensors(); toast('Driver restarted with the new format'); }
    }, key === 'format' ? 'Restarting driver …' : null);
  });
}
settingHandler('seg-format', 'format', (v) => v);
settingHandler('seg-comp', 'compression', (v) => v === 'true');
settingHandler('seg-storage', 'storage', (v) => v);

$('btn-sensors').addEventListener('click', () => loadSensors(true));

$('scan-name').addEventListener('input', render);
$('scan-name').addEventListener('keydown', (ev) => { if (ev.key === 'Enter') $('btn-start').click(); });

$('btn-start').addEventListener('click', () => {
  if (SENS && SENS !== 'measuring' && !SENS.ok) {
    // sensors not ok → ask instead of recording blindly for 30 min
    confirmDlg('The sensors do not deliver the expected rates. Record anyway?', 'Start anyway')
      .then((yes) => { if (yes) startRec(); });
    return;
  }
  startRec();
});

function startRec(force = false) {
  let askForce = null;
  action(async () => {
    try {
      const r = await api('POST', 'record/start', { name: $('scan-name').value, force });
      $('scan-name').value = '';
      toast(r.plan.fits_full_scan ? 'Recording'
        : `Recording – space only for approx. ${minutes(r.plan.remaining_min)}`, 5000);
    } catch (e) {
      if (e.code !== 'space') throw e;
      askForce = e.message;            // ask as soon as the action has finished
    }
  }, 'Starting recording …').then(async () => {
    if (askForce && await confirmDlg(`${askForce}\n\nStart now anyway?`, 'Start anyway')) startRec(true);
  });
}

$('btn-stop').addEventListener('click', async () => {
  if (!(await confirmDlg('Really stop the recording?', 'Stop'))) return;
  let stopped = null;
  await action(async () => {
    stopped = await api('POST', 'record/stop');
    toast(stopped.closed ? `Saved: ${mb(stopped.size_bytes)}` : '⚠ Bag not closed cleanly – reindex needed', 6000);
  }, 'Closing the recording cleanly …');
  if (!stopped || !stopped.closed) return;
  // No stick shown: it may have been ejected after the last transfer but is still plugged in → look for it again
  let stick = ST.stick;
  if (!stick) { try { stick = (await api('POST', 'stick/rescan')).stick; } catch (e) { stick = null; } }
  if (!stick) { toast('No stick – the scan stays on the scanner', 5000); return; }
  if (!stick.usable) { toast(`⚠ ${stick.problem} – the scan stays on the scanner`, 5000); return; }
  if (await confirmDlg(`Transfer to the stick?\n\n${stopped.name} (${mb(stopped.size_bytes)}) will be copied, `
    + 'verified with SHA-256 and the stick ejected safely afterwards. This runs in the background.', 'Transfer')) {
    exportScan(stopped.name);
  }
});

function exportScan(name) {
  action(async () => {
    await api('POST', `scans/${encodeURIComponent(name)}/export`, { eject: true });
    toast('Transfer running in the background');
  });
}

$('scans').addEventListener('click', async (ev) => {
  const b = ev.target.closest('button[data-act]');
  if (!b || b.disabled) return;
  const name = b.dataset.name;
  const scan = SCANS.find((s) => s.name === name);
  if (b.dataset.act === 'export') exportScan(name);
  if (b.dataset.act === 'recover') {
    action(async () => {
      await api('POST', `scans/${encodeURIComponent(name)}/recover`);
      toast('Recovery running (ROS 1 approx. 30 s per GB)', 5000);
    });
  }
  if (b.dataset.act === 'delete') {
    const ok = scan && scan.exported
      ? await confirmDlg(`Delete ${name} from the eMMC?\n\nThe copy on the stick is verified.`, 'Delete')
      : await confirmDlg(`⚠ ${name} is NOT saved on the stick.\n\nDelete permanently? This cannot be undone.`, 'Delete permanently');
    if (!ok) return;
    action(async () => {
      const r = await api('DELETE', `scans/${encodeURIComponent(name)}${scan && scan.exported ? '' : '?force=true'}`);
      toast(`Deleted – ${gb(r.freed_bytes)} freed`);
    });
  }
});

$('btn-eject').addEventListener('click', () => action(async () => {
  await api('POST', 'stick/eject');
  toast('Stick ejected – it can be unplugged', 5000);
}));

$('btn-rescan').addEventListener('click', () => action(async () => {
  const r = await api('POST', 'stick/rescan');
  toast(r.stick ? 'Stick found' : 'No stick found – plug it in again', 5000);
}, 'Searching for the stick …'));

$('btn-off').addEventListener('click', async () => {
  const rec = ST && ST.recording;
  if (!(await confirmDlg(`Shut down the scanner?${rec ? '\n\nThe running recording will be stopped cleanly first.' : ''}`,
    'Shut down'))) return;
  const go = async (force) => {
    await api('POST', 'shutdown', { force });
    $('off-screen').hidden = false;
    offSince = 0;                       // from now on: connection loss = powering off
  };
  try {
    await go(false);
  } catch (e) {
    if (e.code === 'busy' && await confirmDlg(`${e.message}.\n\nShut down anyway? The transfer will be `
      + 'cancelled and has to be repeated later.', 'Shut down anyway')) {
      try { await go(true); } catch (e2) { toast(`⚠ ${e2.message}`, 6000); }
    } else if (e.code !== 'busy') {
      toast(`⚠ ${e.message}`, 6000);
    }
  }
});

$('btn-info').addEventListener('click', () => {
  if (!ST || !OPT) return;
  const ros = ST.container || ST.selected_ros;
  const r = REASONS[ros];
  $('info-title').textContent = r.title;
  $('info-reasons').innerHTML = r.points.map((p) => `<li>${p}</li>`).join('');
  const rows = OPT.ros[ros].combos.slice().sort((a, b) => a.rate_mb_s - b.rate_mb_s).map((c) => {
    const cls = [same(c, ST.settings) ? 'cur' : '', same(c, ST.defaults) ? 'rec' : ''].join(' ');
    return `<tr class="${cls}"><td>${comboLabel(c, ros)}</td><td class="num">${gb(per30(c.rate_mb_s))}</td></tr>`;
  });
  $('info-table').innerHTML = `<tr><th>Setting</th><th class="num">30 min</th></tr>${rows.join('')}`;
  $('info-notes').innerHTML = NOTES.concat(ros === 2 ? NOTES_ROS2 : [])
    .concat(['★ = recommended, bold = currently selected']).map((n) => `<li>${n}</li>`).join('');
  $('dlg-info').showModal();
});

document.addEventListener('visibilitychange', () => { if (!document.hidden) poll(); });

// ------------------------------------------------------------------ start
(async function init() {
  for (;;) {
    try { OPT = await api('GET', 'options'); break; } catch (e) {
      $('banner').hidden = false;
      $('banner').textContent = '⚠ No connection to the scanner';
      await new Promise((r) => setTimeout(r, POLL_MS));
    }
  }
  await poll();
  setInterval(poll, POLL_MS);
  setInterval(tick, 1000);
}());
