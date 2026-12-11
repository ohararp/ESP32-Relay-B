// Control page for the ESP32-Relay-B outlet. Plain JavaScript, no build step.
'use strict';

const $ = (id) => document.getElementById(id);
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

// ---- API -------------------------------------------------------------------
async function api(path) {
  const r = await fetch(path, { cache: 'no-store' });
  if (!r.ok) throw new Error(path + ': ' + r.status);
  return r.json();
}

// State-changing requests carry X-Outlet (the device refuses them without it), and the access code
// from the display when one has been typed under Device (the device asks for it where it is needed).
function headers(type) {
  const h = { 'X-Outlet': '1', 'Content-Type': type };
  const code = $('accessCode').value.trim();
  if (code) h['X-Outlet-Code'] = code;
  return h;
}
async function send(path, params, method = 'POST') {
  const r = await fetch(path, {
    method,
    headers: headers('application/x-www-form-urlencoded'),
    body: params ? new URLSearchParams(params).toString() : undefined,
  });
  if (!r.ok) throw new Error((await r.text()) || r.status);
  return r.json();
}

let toastTimer;
function toast(text) {
  $('toast').textContent = text;
  $('toast').classList.add('show');
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $('toast').classList.remove('show'), 3000);
}

async function act(fn, done) {
  try {
    const r = await fn();
    if (r && r.error) toast(r.error);
    else if (done) toast(done);
    return r;
  } catch (e) {
    toast('Failed: ' + e.message);
  }
}

// ---- Formatting --------------------------------------------------------------
const fix = (v, d) => (v == null || isNaN(v) ? '-' : Number(v).toFixed(d));
const two = (n) => String(n).padStart(2, '0');
function hms(s) {
  return Math.floor(s / 3600) + ':' + two(Math.floor(s / 60) % 60) + ':' + two(s % 60);
}
function hm(min) {
  return Math.floor(min / 60) + 'h ' + two(min % 60) + 'm';
}
function clockTime(epoch) {
  const d = new Date(epoch * 1000);
  return two(d.getHours()) + ':' + two(d.getMinutes());
}
function dateTime(epoch) {
  const d = new Date(epoch * 1000);
  return d.toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) + ' ' + clockTime(epoch);
}
function bytes(n) {
  if (n >= 1e9) return (n / 1e9).toFixed(1) + ' GB';
  if (n >= 1e6) return (n / 1e6).toFixed(1) + ' MB';
  if (n >= 1e3) return (n / 1e3).toFixed(1) + ' kB';
  return n + ' B';
}
function dot(id, ok) {
  $(id).className = 'dot ' + (ok ? 'ok' : 'bad');
}

// ---- Live readings and relay -------------------------------------------------
let relayOn = false;

function showRelay(r) {
  relayOn = r.on;
  const b = $('toggle');
  b.textContent = r.on ? 'ON' : 'OFF';
  b.classList.toggle('on', r.on);
  let note = (r.on ? 'On' : 'Off') + (r.since ? ' since ' + dateTime(r.since) : '') + ', by ' + r.source;
  if (r.on && !r.zc) note += ' (not at a zero crossing)';
  if (r.start_wait_s && r.start_target) note = 'Off. Switching on in ' + r.start_wait_s + ' s (wait after a power cut)';
  else if (r.min_off_left_s) note += '. Minimum off time: ' + r.min_off_left_s + ' s left';
  else if (r.crash_hold && !r.on) note += '. Held off after repeated unplanned restarts: switch on by hand';
  $('relayNote').textContent = note;
  $('tripBox').classList.toggle('hidden', !r.tripped);
  const TRIPS = {
    'overload': 'Overload' + (r.trip_amps ? ' ' + fix(r.trip_amps, 1) + ' A' : '') + ': the current stayed above the limit.',
    'over-current': 'Over-current: the meter chip signalled a current far above the rating.',
    'meter-fault': 'Meter fault: the meter stopped reporting while the outlet was on.',
  };
  $('tripText').textContent = (TRIPS[r.trip_cause] || 'Tripped.') + ' The outlet is off and stays off until this is cleared.';
  $('timerCancel').classList.toggle('hidden', !r.timer_s);
  $('timerLeft').textContent = r.timer_s ? 'off in ' + hms(r.timer_s) : '';
}

async function pollCurrent() {
  try {
    const c = await api('/api/current');
    $('power').textContent = fix(c.power_w, c.power_w < 100 ? 1 : 0);
    $('voltage').textContent = fix(c.voltage_v, 1);
    $('current').textContent = fix(c.current_a, 3);
    $('pf').textContent = c.pf > 0 ? fix(c.pf, 2) : '-';
    $('freq').textContent = c.mains ? fix(c.freq_hz, 2) : '-';
    $('today').textContent = fix(c.today_kwh, 3);
    $('cost').textContent = fix(c.cost_today, 2);
    $('onToday').textContent = hm(Math.floor(c.on_s_today / 60));
    $('total').textContent = fix(c.energy_kwh, c.energy_kwh < 100 ? 2 : 1);
    $('clock').textContent = c.time_valid ? c.iso : 'clock not set';
    if (!c.time_valid) offerTime();
    dot('dTime', c.time_valid);
    dot('dMains', c.mains);
    showRelay(c.relay);
    if (c.relay.on && c.mains && !c.relay.tripped) {
      $('relayNote').textContent += c.load_seen ? '. Load drawing' : '. No load seen';
    }
    $('stuckBox').classList.toggle('hidden', !c.alarm_stuck);
    $('noLoadBox').classList.toggle('hidden', !c.alarm_no_load);
    $('zcBox').classList.toggle('hidden', !c.warn_zero_cross);
  } catch (e) {
    $('clock').textContent = 'not reachable';
  }
}

// The outlet has no clock of its own (no RTC, no internet): give it this device's time. Once per page load.
let timeOffered = false;
async function offerTime() {
  if (timeOffered) return;
  timeOffered = true;
  try {
    const r = await send('/api/time', { epoch: Math.floor(Date.now() / 1000) });
    if (r.set) toast('Clock set from this device');
  } catch (e) { timeOffered = false; }
}

$('toggle').onclick = async () => {
  const r = await act(() => send('/api/relay', { on: 'toggle' }));
  if (r) showRelay(r.relay);
};
$('clearTrip').onclick = async () => {
  const r = await act(() => send('/api/relay', { clear_trip: 1 }), 'Overload cleared');
  if (r) showRelay(r.relay);
};
$('timerStart').onclick = async () => {
  const r = await act(() => send('/api/relay', { timer: $('timerMin').value }));
  if (r) showRelay(r.relay);
};
$('timerCancel').onclick = async () => {
  const r = await act(() => send('/api/relay', { timer: 0 }), 'Timer cancelled');
  if (r) showRelay(r.relay);
};

// ---- History chart -------------------------------------------------------------
// One measure at a time on a single axis; shaded bands mark when the outlet was on.
const MEASURES = { 1: ['Power, W', 'W', 1], 2: ['Voltage, V', 'V', 1], 3: ['Current, A', 'A', 3] };
let range = 'live', measure = 1, series = null, bands = [];

const bandPlugin = {
  id: 'bands',
  beforeDatasetsDraw(chart) {
    const { ctx, chartArea: a, scales: { x } } = chart;
    ctx.save();
    ctx.fillStyle = css('--band');
    for (const [t0, t1] of bands) {
      const x0 = Math.max(a.left, x.getPixelForValue(t0 * 1000));
      const x1 = Math.min(a.right, x.getPixelForValue(t1 * 1000));
      if (x1 > x0) ctx.fillRect(x0, a.top, x1 - x0, a.bottom - a.top);
    }
    ctx.restore();
  },
};

// Vertical hairline at the hovered time.
const crosshair = {
  id: 'crosshair',
  afterDatasetsDraw(chart) {
    const act = chart.tooltip && chart.tooltip.getActiveElements();
    if (!act || !act.length) return;
    const { ctx, chartArea: a } = chart;
    ctx.save();
    ctx.strokeStyle = css('--axis');
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.moveTo(act[0].element.x, a.top);
    ctx.lineTo(act[0].element.x, a.bottom);
    ctx.stroke();
    ctx.restore();
  },
};

function tickTime(ms) {
  const d = new Date(ms);
  if (range === 'week') return d.toLocaleDateString(undefined, { weekday: 'short' }) + ' ' + two(d.getHours()) + 'h';
  return two(d.getHours()) + ':' + two(d.getMinutes());
}

function axisStyle() {
  return { grid: { color: css('--grid') }, border: { color: css('--axis') }, ticks: { color: css('--text2') } };
}

const chart = new Chart($('chart'), {
  type: 'line',
  data: { datasets: [{ data: [], borderColor: css('--series'), borderWidth: 2, pointRadius: 0,
                       pointHoverRadius: 4, pointHoverBackgroundColor: css('--series'), tension: 0, spanGaps: false }] },
  options: {
    responsive: true, maintainAspectRatio: false, animation: false, parsing: false,
    interaction: { mode: 'index', intersect: false },
    scales: {
      x: { type: 'linear', ...axisStyle(), ticks: { color: css('--text2'), maxTicksLimit: 8, callback: tickTime } },
      y: { beginAtZero: true, ...axisStyle() },
    },
    plugins: {
      legend: { display: false },
      tooltip: {
        displayColors: false,
        callbacks: {
          title: (items) => dateTime(items[0].parsed.x / 1000),
          label: (item) => fix(item.parsed.y, MEASURES[measure][2]) + ' ' + MEASURES[measure][1],
        },
      },
    },
  },
  plugins: [bandPlugin, crosshair],
});

function drawSeries() {
  if (!series) return;
  const pts = [];
  let last = 0;
  for (const row of series.data) {
    // A hole in the data (device off, clock not set) breaks the line.
    if (last && row[0] - last > 3 * series.step_s) pts.push({ x: (last + series.step_s) * 1000, y: NaN });
    pts.push({ x: row[0] * 1000, y: row[measure] });
    last = row[0];
  }
  chart.data.datasets[0].data = pts;
  chart.options.scales.x.min = series.start * 1000;
  chart.options.scales.x.max = series.end * 1000;
  chart.options.scales.y.beginAtZero = measure !== 2; // voltage: zoom in on the variation
  $('chartTitle').textContent = MEASURES[measure][0];
  $('chartNote').textContent = series.data.length ? '' : 'No data yet for this period';
  chart.update();
}

async function loadSeries() {
  try {
    const s = await api('/api/series?range=' + range);
    const ev = await api('/api/events?since=' + s.start);
    // Turn the switch events into [start, end] intervals.
    bands = [];
    let on = ev.on_at_since, t0 = s.start;
    for (const [t, state] of ev.events) {
      if (state && !on) t0 = t;
      if (!state && on) bands.push([t0, t]);
      on = !!state;
    }
    if (on) bands.push([t0, s.end]);
    series = s;
    drawSeries();
  } catch (e) { /* keep the previous chart */ }
}

function segment(id, attr, apply) {
  $(id).onclick = (e) => {
    const b = e.target.closest('button');
    if (!b) return;
    for (const x of $(id).children) x.classList.toggle('sel', x === b);
    apply(b.dataset[attr]);
  };
}
segment('range', 'r', (r) => { range = r; loadSeries(); });
segment('measure', 'm', (m) => { measure = Number(m); drawSeries(); });

// ---- Energy per day ------------------------------------------------------------
const daily = new Chart($('daily'), {
  type: 'bar',
  data: { labels: [], datasets: [{ data: [], backgroundColor: css('--series'), borderRadius: 4,
                                   maxBarThickness: 36, hoverBackgroundColor: css('--series-hi') }] },
  options: {
    responsive: true, maintainAspectRatio: false, animation: false,
    scales: { x: { ...axisStyle(), grid: { display: false } }, y: { beginAtZero: true, ...axisStyle() } },
    plugins: {
      legend: { display: false },
      tooltip: { displayColors: false, callbacks: { label: (i) => fix(i.parsed.y, 3) + ' kWh' } },
    },
  },
});

async function loadDaily() {
  try {
    const d = await api('/api/daily');
    const rows = d.days.concat([{ date: 'Today', ...d.today }]);
    daily.data.labels = rows.map((r) => (r.date === 'Today' ? 'Today' : r.date.slice(5)));
    daily.data.datasets[0].data = rows.map((r) => r.kwh);
    daily.update();
    const body = $('dailyRows');
    body.replaceChildren();
    for (const r of rows.slice().reverse()) {
      const tr = body.insertRow();
      tr.insertCell().textContent = r.date;
      for (const v of [fix(r.kwh, 3), fix(r.cost, 2), hm(r.on_min)]) {
        const c = tr.insertCell();
        c.className = 'num';
        c.textContent = v;
      }
    }
  } catch (e) { /* keep */ }
}

// ---- Schedule --------------------------------------------------------------------
function buildSchedule(entries) {
  const body = $('sched').tBodies[0];
  body.replaceChildren();
  entries.forEach((e, i) => {
    const tr = body.insertRow();
    tr.insertCell().innerHTML = '<input type="checkbox" class="en">';
    tr.insertCell().innerHTML = '<input type="time" class="tm">';
    tr.insertCell().innerHTML = '<select class="ac"><option value="1">Switch on</option><option value="0">Switch off</option></select>';
    const days = tr.insertCell();
    days.innerHTML = '<div class="days">' + 'SMTWTFS'.split('').map((d, k) =>
      '<label>' + d + '<input type="checkbox" class="dy" data-bit="' + k + '"></label>').join('') + '</div>';
    tr.querySelector('.en').checked = e.enabled;
    tr.querySelector('.tm').value = two(e.hour) + ':' + two(e.minute);
    tr.querySelector('.ac').value = e.on ? '1' : '0';
    tr.querySelectorAll('.dy').forEach((c) => { c.checked = !!(e.days & (1 << c.dataset.bit)); });
  });
}

$('schedSave').onclick = async () => {
  const params = {};
  [...$('sched').tBodies[0].rows].forEach((tr, i) => {
    const [h, m] = (tr.querySelector('.tm').value || '00:00').split(':').map(Number);
    let days = 0;
    tr.querySelectorAll('.dy').forEach((c) => { if (c.checked) days |= 1 << c.dataset.bit; });
    params['e' + i] = [tr.querySelector('.en').checked ? 1 : 0, days, h, m, tr.querySelector('.ac').value].join(',');
  });
  const r = await act(() => send('/api/schedule', params), 'Schedule saved');
  if (r) buildSchedule(r.entries);
};

// ---- Settings ----------------------------------------------------------------------
const SET_FIELDS = ['hostname', 'tz', 'ntp', 'mqtt_uri', 'mqtt_user', 'power_on', 'zc_lead_on_us',
                    'zc_lead_off_us', 'overload_a', 'overload_s', 'price', 'log_period_min', 'restart_delay_s',
                    'min_off_s', 'expect_w', 'expect_s'];

function showSettings(s) {
  for (const f of SET_FIELDS) $('s_' + f).value = s[f];
  $('s_zc_enable').value = s.zc_enable ? '1' : '0';
  $('s_mqtt_pass').value = '';
  $('s_mqtt_pass').placeholder = s.mqtt_pass_set ? 'unchanged' : 'none';
  $('title').textContent = s.hostname;
  document.title = s.hostname;
  document.querySelector('meta[name="apple-mobile-web-app-title"]').content = s.hostname;
}

$('setSave').onclick = async () => {
  const p = {};
  for (const f of SET_FIELDS) p[f] = $('s_' + f).value;
  p.zc_enable = $('s_zc_enable').value;
  if ($('s_mqtt_pass').value) p.mqtt_pass = $('s_mqtt_pass').value; // only when typed
  const r = await act(() => send('/api/settings', p));
  await act(() => send('/api/oled', { policy: $('s_oled').value }));
  if (!r) return;
  showSettings(r);
  toast(r.restarting ? 'Saved. The outlet is restarting...' : 'Settings saved');
  if (r.restarting) setTimeout(() => { location.href = 'http://' + r.hostname + '.local/'; }, 8000);
};

// ---- Calibration ---------------------------------------------------------------------
function showCal(c) {
  $('c_v').textContent = fix(c.voltage_v, 1);
  $('c_i').textContent = fix(c.current_a, 3);
  $('c_p').textContent = fix(c.power_w, 1);
  $('g_v').textContent = fix(c.v_gain, 4);
  $('g_i').textContent = fix(c.i_gain, 4);
  $('g_p').textContent = fix(c.p_gain, 4);
}
async function loadCal() {
  try { showCal(await api('/api/cal')); } catch (e) { /* keep */ }
}
$('calApply').onclick = async () => {
  const p = {};
  for (const k of ['ref_v', 'ref_i', 'ref_p']) if ($(k).value) p[k] = $(k).value;
  if (!Object.keys(p).length) return toast('Enter at least one reference value');
  const r = await act(() => send('/api/cal', p), 'Calibration applied');
  if (r) { showCal(r); for (const k of ['ref_v', 'ref_i', 'ref_p']) $(k).value = ''; }
};
$('calReset').onclick = async () => {
  if (!confirm('Reset all three calibration gains to 1.0?')) return;
  const r = await act(() => send('/api/cal', { reset: 1 }), 'Gains reset');
  if (r) showCal(r);
};

// ---- Files -------------------------------------------------------------------------------
async function loadFiles() {
  try {
    const files = await api('/api/files');
    files.sort((a, b) => (a.name < b.name ? 1 : -1));
    const body = $('files');
    body.replaceChildren();
    for (const f of files) {
      const tr = body.insertRow();
      const a = document.createElement('a');
      a.href = '/logs?name=' + encodeURIComponent(f.name);
      a.download = f.name;
      a.textContent = f.name;
      tr.insertCell().append(a);
      const size = tr.insertCell();
      size.className = 'num';
      size.textContent = bytes(f.size);
      const del = document.createElement('button');
      del.textContent = 'Delete';
      del.onclick = async () => {
        if (!confirm('Delete ' + f.name + ' from the SD card?')) return;
        await act(() => send('/logs?name=' + encodeURIComponent(f.name), null, 'DELETE'), 'Deleted');
        loadFiles();
      };
      tr.insertCell().append(del);
    }
  } catch (e) { /* keep */ }
}

// ---- Device ------------------------------------------------------------------------------------
async function loadHealth() {
  try {
    const h = await api('/api/health');
    dot('dWifi', h.wifi_connected);
    dot('dSd', h.sd_present);
    $('rssi').textContent = h.wifi_connected ? h.wifi_rssi + ' dBm' : '';
    $('sdInfo').textContent = h.sd_present
      ? bytes(h.sd_free) + ' free of ' + bytes(h.sd_total)
      : (h.sd_card ? 'Card closed: remove and re-insert it to log again' : 'No SD card: nothing is being logged');
    $('s_oled').value = h.oled.policy;
    $('setupCard').classList.toggle('hidden', !h.setup_mode);
    $('setupHost').textContent = 'http://' + h.hostname + '.local/';
    const rows = [
      ['Firmware', h.version + ' (' + h.built + ')'], ['ESP-IDF', h.idf + ', slot ' + h.slot],
      ['Address', h.ip || '-'], ['Up for', hm(Math.floor(h.uptime_s / 60))],
      ['Clock', h.clock_source + (h.rtc ? ' (RTC fitted)' : ' (no RTC)')],
      ['Last NTP sync', h.last_ntp ? dateTime(h.last_ntp) : 'never'],
      ['Chart memory', h.ring_count + ' of ' + h.ring_capacity + ' samples'],
      ['Free memory', bytes(h.heap_free) + ' + ' + bytes(h.psram_free) + ' PSRAM'],
      ['MQTT', !h.mqtt_enabled ? 'off' : (h.mqtt_connected ? 'connected' : 'not connected')],
      ['Display', h.oled.present ? (h.oled.lit ? 'on' : 'off') : 'not found'],
    ];
    if (h.log) {
      // Rows wait in memory and are written together; dropped = no card, full card or full buffer.
      const l = h.log;
      rows.push(['Log writes', 'every ' + Math.round(l.period_s / 60) + ' min, ' + l.waiting + ' waiting, last '
        + (l.last_write ? dateTime(l.last_write) : 'none yet') + (l.dropped ? ', ' + l.dropped + ' dropped' : '')
        + (l.card_low ? '. CARD NEARLY FULL: logging has stopped, delete files to resume' : '')]);
    }
    if (h.zero_cross) {
      // The detector pulse: the tracker takes 0.3 to 6 ms; a board whose pulses are refused never locks.
      const z = h.zero_cross;
      rows.push(['Zero-cross', (z.locked ? 'locked, pulse ' + fix(z.width_us / 1000, 2) + ' ms' : 'not locked')
        + (z.refused ? ', ' + z.refused + ' refused (last ' + fix(z.refused_width_us / 1000, 2) + ' ms)' : '')]);
    }
    $('codeRow').classList.toggle('hidden', h.code_needed === false);
    if (h.cores) {
      // Which core does what: core 1 should hold only the meter tasks and the power interrupts.
      const c = h.cores, on = (n) => c.tasks.filter((t) => t.core === n).map((t) => t.name).join(', ') || '-';
      const core = (n) => (n < 0 ? 'not running' : 'core ' + n);
      rows.push(['Power interrupts', 'meter and zero-cross: ' + core(c.meter_isr) + ', relay timer: ' + core(c.relay_timer)]);
      rows.push(['Core ' + c.power + ' (power)', on(c.power)]);
      rows.push(['Core ' + (1 - c.power), on(1 - c.power)]);
      rows.push(['Any core', on(-1)]);
    }
    const body = $('device');
    body.replaceChildren();
    for (const [k, v] of rows) {
      const tr = body.insertRow();
      tr.insertCell().textContent = k;
      tr.insertCell().textContent = v;
    }
    return h;
  } catch (e) { return null; }
}

$('fwUpload').onclick = () => {
  const file = $('fwFile').files[0];
  if (!file) return toast('Choose a .bin file first');
  if (!confirm('Upload ' + file.name + ' (' + bytes(file.size) + ')? The outlet restarts afterwards.')) return;
  const x = new XMLHttpRequest();
  x.open('POST', '/api/ota');
  for (const [k, v] of Object.entries(headers('application/octet-stream'))) x.setRequestHeader(k, v);
  x.upload.onprogress = (e) => { $('fwStatus').textContent = Math.round(100 * e.loaded / e.total) + ' %'; };
  x.onload = () => {
    if (x.status === 200) {
      $('fwStatus').textContent = 'Done. Restarting...';
      setTimeout(() => location.reload(), 10000);
    } else {
      $('fwStatus').textContent = 'Failed: ' + x.responseText;
    }
  };
  x.onerror = () => { $('fwStatus').textContent = 'Upload failed'; };
  $('fwUpload').disabled = true;
  x.send(file);
};
// ---- Board checks ---------------------------------------------------------------------------------
function showChecks(b) {
  if (!b) return;
  const MARK = { pass: 'ok', warn: 'warn', fail: 'FAIL', wait: '...' };
  $('checksSum').textContent = b.pass + ' pass, ' + b.warn + ' warning, ' + b.fail + ' fail, ' + b.wait + ' waiting'
    + (b.record.locked ? ' (record locked in' + (b.record.epoch ? ' ' + dateTime(b.record.epoch) : '') + ')' : '');
  const body = $('checks');
  body.replaceChildren();
  for (const c of b.checks) {
    const tr = body.insertRow();
    const m = tr.insertCell();
    m.textContent = MARK[c.status] || c.status;
    if (c.status === 'fail' || c.status === 'warn') m.style.color = css('--accent');
    tr.insertCell().textContent = c.what;
    tr.insertCell().textContent = c.note;
  }
  if (b.fail) $('checksBox').open = true; // a failed check is shown without asking
}
async function loadChecks() {
  try { showChecks(await api('/api/bringup')); } catch (e) { /* older firmware */ }
}
$('checksRun').onclick = loadChecks;
$('checksLock').onclick = async () => {
  const r = await act(() => send('/api/bringup', { lock: 1 }), 'Locked in');
  showChecks(r);
};
$('checksUnlock').onclick = async () => {
  if (!confirm('Forget the locked-in record of this board?')) return;
  showChecks(await act(() => send('/api/bringup', { lock: 0 }), 'Record forgotten'));
};

$('setRestore').onclick = async () => {
  const file = $('setFile').files[0];
  if (!file) return toast('Choose a settings.json file first');
  if (!confirm('Replace the outlet settings, the schedule and the calibration with ' + file.name + '?')) return;
  const text = await file.text();
  try {
    const r = await fetch('/api/settings/file', { method: 'POST', headers: headers('application/json'), body: text });
    if (!r.ok) throw new Error((await r.text()) || r.status);
    showSettings(await r.json());
    buildSchedule((await api('/api/schedule')).entries);
    loadCal();
    toast('Settings restored');
  } catch (e) {
    toast('Failed: ' + e.message);
  }
};
$('setClock').onclick = async () => {
  const r = await act(() => send('/api/time', { epoch: Math.floor(Date.now() / 1000), force: 1 }), 'Clock set from this device');
  if (r) loadHealth();
};
$('restart').onclick = async () => {
  if (!confirm('Restart the outlet? The relay opens for about two seconds.')) return;
  await act(() => send('/api/restart'), 'Restarting...');
  setTimeout(() => location.reload(), 8000);
};
$('energyReset').onclick = async () => {
  if (!confirm('Set the lifetime energy total to zero? This cannot be undone.')) return;
  await act(() => send('/api/energy/reset'), 'Energy total reset');
};

// ---- Wi-Fi setup -----------------------------------------------------------------------------------
async function scanWifi() {
  const list = $('wifiList');
  list.replaceChildren(new Option('Scanning...', ''));
  try {
    const aps = await api('/api/wifi/scan');
    list.replaceChildren(new Option(aps.length ? 'Choose a network' : 'No networks found', ''));
    for (const ap of aps) list.add(new Option(ap.ssid + ' (' + ap.rssi + ' dBm' + (ap.secure ? '' : ', open') + ')', ap.ssid));
  } catch (e) {
    list.replaceChildren(new Option('Scan failed', ''));
  }
}
$('wifiScan').onclick = scanWifi;
$('wifiList').onchange = () => { $('wifiSsid').value = $('wifiList').value; };
$('wifiSave').onclick = async () => {
  const ssid = $('wifiSsid').value.trim();
  if (!ssid) return toast('Choose or type a network name');
  const r = await act(() => send('/api/wifi', { ssid, password: $('wifiPass').value }));
  if (r) toast('Saved. Join your network, then open http://' + r.hostname + '.local/');
};

// A phone freezes the page in the background: refresh at once when it comes back.
document.addEventListener('visibilitychange', () => {
  if (document.visibilityState !== 'visible') return;
  pollCurrent();
  loadSeries();
  loadHealth();
});

// ---- Start ---------------------------------------------------------------------------------------------
(async function start() {
  pollCurrent();
  setInterval(pollCurrent, 1000);
  const h = await loadHealth();
  if (h && h.setup_mode) scanWifi();
  setInterval(loadHealth, 30000);
  loadSeries();
  setInterval(loadSeries, 10000);
  loadDaily();
  setInterval(loadDaily, 300000);
  loadFiles();
  setInterval(loadFiles, 60000);
  loadCal();
  setInterval(loadCal, 5000);
  loadChecks();
  setInterval(loadChecks, 60000);
  try { showSettings(await api('/api/settings')); } catch (e) { /* later */ }
  try { buildSchedule((await api('/api/schedule')).entries); } catch (e) { /* later */ }
})();
