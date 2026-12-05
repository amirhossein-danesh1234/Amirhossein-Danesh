import { tz, dayAt, clockAt, moveDay, ranges, pause, mean, hourly, dayView, summarize, markdown, rawCsv, summaryCsv } from './analytics.js';

const $ = (id) => document.getElementById(id);
const local = location.hostname === '127.0.0.1';
const enc = new TextEncoder();
const fa = new Intl.NumberFormat('fa-IR', { maximumFractionDigits: 1 });
const number = (value) => value === null || value === undefined ? '—' : fa.format(value);
const minutes = (value) => value === null ? '—' : number(value / 60) + ' دقیقه';
const areaNames = { Study: 'مطالعه', Work: 'کار', Personal: 'شخصی', Other: 'سایر', Unspecified: 'بدون دسته' };
const modeNames = { timer: 'تایمر', stopwatch: 'کرنومتر', manual: 'دستی' };
const activities = ['Deep Work', 'Learning', 'Problem Solving', 'Coding', 'Management', 'Admin', 'Other'];
const activityNames = ['کار عمیق', 'یادگیری', 'حل مسئله', 'برنامه‌نویسی', 'مدیریت', 'اداری', 'سایر'];
const outcomes = ['Completed', 'Partial', 'Not Completed'];
const sessionForm = $('session-form');
const categoryForm = $('category-form');
const field = (form, key) => form.elements.namedItem(key);
const storageKey = 'focus-tracker-key';
const fragment = new URLSearchParams(location.hash.slice(1));
let secret = fragment.get('key') || sessionStorage.getItem(storageKey) || '';
if (location.hash) history.replaceState(null, '', location.pathname);
let rows = [], categories = [], goal = 0, selected = null, activeReport = null, syncing = false;
let noticeTimer;

function el(tag, value = '', className = '') {
  const node = document.createElement(tag);
  node.textContent = value;
  node.className = className;
  return node;
}

function status(message, temporary = false) {
  clearTimeout(noticeTimer);
  $('status').textContent = message;
  $('status').hidden = !message;
  if (temporary) noticeTimer = setTimeout(() => status(''), 3500);
}

function resetOptions(select, pairs, empty) {
  const previous = select.value;
  select.replaceChildren(new Option(empty, ''), ...pairs.map(([value, name]) => new Option(name, value)));
  select.value = pairs.some(([value]) => value === previous) ? previous : '';
}

const areaOptions = Object.keys(areaNames).filter(value => value !== 'Unspecified').map(value => [value, areaNames[value]]);
const activityOptions = activities.map((value, index) => [value, activityNames[index]]);
const scores = ['1', '2', '3', '4', '5'].map(value => [value, number(Number(value))]);
resetOptions($('activity'), activityOptions, 'همه');
resetOptions($('quality'), scores, 'همه');
resetOptions(field(sessionForm, 'area'), areaOptions, 'اختیاری');
resetOptions(field(sessionForm, 'activity'), activityOptions, 'اختیاری');
resetOptions(field(sessionForm, 'quality'), scores, 'اختیاری');
resetOptions(field(sessionForm, 'energy'), scores, 'اختیاری');
resetOptions(field(sessionForm, 'outcome'), outcomes.map((value, index) => [value, ['کامل', 'بخشی', 'انجام نشد'][index]]), 'اختیاری');
resetOptions(field(categoryForm, 'area'), areaOptions, 'انتخاب حوزه');

const derive = (label) => crypto.subtle.digest('SHA-256', enc.encode('Focus Tracker ' + label + '\n' + secret));
const hex = (buffer) => Array.from(new Uint8Array(buffer), byte => byte.toString(16).padStart(2, '0')).join('');

async function remoteRequest(path, signing) {
  const stamp = String(Math.floor(Date.now() / 1000));
  const bodyHash = hex(await crypto.subtle.digest('SHA-256', new Uint8Array()));
  const signed = await crypto.subtle.sign('HMAC', signing, enc.encode([stamp, 'GET', path, bodyHash].join('\n')));
  const response = await fetch(path, { headers: { 'X-Focus-Time': stamp, 'X-Focus-Signature': hex(signed) }, cache: 'no-store', redirect: 'error' });
  if (response.status === 401) throw new Error('کلید یا ساعت دستگاه را بررسی کنید.');
  if (!response.ok) throw new Error('دریافت داده از سرور ممکن نبود.');
  return response.json();
}

async function remoteData() {
  const signing = await crypto.subtle.importKey('raw', await derive('signing'), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  const encryption = await crypto.subtle.importKey('raw', await derive('encryption'), 'AES-GCM', false, ['decrypt']);
  let cursor = '';
  const records = [];
  do {
    const data = await remoteRequest('/focus/api/sessions' + (cursor ? '?after=' + cursor : ''), signing);
    const page = await Promise.all(data.rows.map(async ({ id, revision, cipher }) => {
      const sealed = Uint8Array.from(atob(cipher.replaceAll('-', '+').replaceAll('_', '/')), char => char.charCodeAt(0));
      const decoded = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: sealed.slice(0, 12), additionalData: enc.encode(id + ':' + revision) }, encryption, sealed.slice(12));
      return JSON.parse(new TextDecoder().decode(decoded));
    }));
    records.push(...page);
    cursor = data.next;
  } while (cursor);
  return { rows: records, categories: [], goal: 0 };
}

async function localData(change) {
  const headers = { Authorization: 'Bearer ' + secret };
  if (change) headers['Content-Type'] = 'application/json';
  const response = await fetch('/focus/api/local', { headers, cache: 'no-store', redirect: 'error',
    method: change ? 'POST' : 'GET', body: change ? JSON.stringify(change) : undefined });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error);
  return result;
}

async function refresh() {
  if (!secret || syncing) return;
  syncing = true;
  $('refresh').disabled = true;
  try {
    const data = await (local ? localData() : remoteData());
    sessionStorage.setItem(storageKey, secret);
    rows = data.rows.sort((a, b) => b.day.localeCompare(a.day) || ((ranges(b)[0]?.start || 0) - (ranges(a)[0]?.start || 0)));
    categories = data.categories;
    goal = data.goal;
    const projects = [...new Set(rows.map(row => row.context.project).filter(Boolean))].sort();
    resetOptions($('project'), projects.map(value => [value, value]), 'همه');
    $('project-options').replaceChildren(...categories.filter(item => item.enabled).map(item => new Option(item.name, item.name)));
    $('unlock').hidden = true;
    $('dashboard').hidden = false;
    $('actions').hidden = false;
    $('local-actions').hidden = !local;
    $('logout').hidden = local;
    $('source').textContent = local ? 'دادهٔ لپ‌تاپ' : 'دادهٔ همگام‌شده';
    status('');
    render();
  } catch (error) {
    status(error.message || 'ارتباط با داشبورد برقرار نشد.');
  } finally {
    syncing = false;
    $('refresh').disabled = false;
  }
}

function showLogin() {
  $('unlock').hidden = local;
  $('dashboard').hidden = true;
  $('actions').hidden = true;
  if (local && !secret) status('داشبورد را از برنامهٔ ویندوز باز کنید.');
}
$('login').addEventListener('submit', (event) => {
  event.preventDefault();
  secret = field(event.currentTarget, 'key').value.trim();
  refresh();
});
$('logout').onclick = () => {
  secret = '';
  rows = [];
  sessionStorage.removeItem(storageKey);
  $('login').reset();
  status('');
  showLogin();
};
$('refresh').onclick = refresh;

function preset(days) {
  $('last').value = dayAt();
  $('first').value = moveDay(dayAt(), 1 - days);
  document.querySelectorAll('[data-range]').forEach(button => button.setAttribute('aria-pressed', Number(button.dataset.range) === days));
  render();
}
document.querySelectorAll('[data-range]').forEach(button => { button.onclick = () => preset(Number(button.dataset.range)); });
for (const id of ['first', 'last', 'project', 'activity', 'quality', 'search']) {
  $(id).addEventListener('input', () => {
    if (id === 'first' || id === 'last') document.querySelectorAll('[data-range]').forEach(button => button.setAttribute('aria-pressed', 'false'));
    render();
  });
}

function cards(report) {
  const has = report.selected.length > 0;
  const values = [
    ['تمرکز ثبت‌شده', has ? minutes(report.actual) : '—', number(report.recorded.length) + ' روز دارای داده'],
    ['میانگین روزانه', minutes(report.meanDay), goal ? 'هدف روزانه ' + number(goal) + ' دقیقه' : 'بر اساس روزهای دارای داده'],
    ['تعداد جلسات', number(report.selected.length), 'میانگین ' + minutes(report.meanSession) + ' · میانه ' + minutes(report.medianSession)],
    ['طولانی‌ترین بخش پیوسته', minutes(report.longest), 'وقفه‌ها ' + (has ? minutes(report.paused) : '—')],
    ['میانگین کیفیت / انرژی', number(report.quality) + ' / ' + number(report.energy), number(report.qualityCount) + ' ارزیابی کیفیت'],
    ['جلسات کامل', report.outcomeCount ? number(100 * (report.outcomes.get('Completed')?.length || 0) / report.outcomeCount) + '٪' : '—',
      number(report.outcomeCount) + ' نتیجهٔ ثبت‌شده'],
    ['واقعی نسبت به برنامه', report.planned ? number(100 * report.plannedActual / report.planned) + '٪' : '—',
      report.planned ? minutes(report.plannedActual) + ' از ' + minutes(report.planned) : 'بدون جلسهٔ برنامه‌دار'],
    ['پوشش زمانی', number(report.recorded.length) + ' از ' + number(report.days.length) + ' روز',
      number(report.timed) + ' جلسه با ساعت واقعی'],
  ];
  $('stats').replaceChildren(...values.map(([label, value, note]) => {
    const card = el('article');
    card.append(el('span', label), el('strong', value), el('small', note));
    return card;
  }));
}

function drawTrend(report) {
  const canvas = $('trend'), days = report.days;
  const isEmpty = !report.recorded.length;
  canvas.hidden = isEmpty;
  $('trend-empty').hidden = !isEmpty;
  if (isEmpty) return;
  const width = canvas.clientWidth, height = canvas.clientHeight, scale = devicePixelRatio || 1;
  canvas.width = width * scale;
  canvas.height = height * scale;
  const ctx = canvas.getContext('2d');
  ctx.scale(scale, scale);
  const max = Math.max(3600, ...days.map(day => day.time || 0));
  const step = (width - 51) / days.length, chartHeight = height - 31;
  ctx.font = '11px Segoe UI';
  ctx.textAlign = 'left';
  ctx.strokeStyle = '#8da6bf54';
  ctx.fillStyle = getComputedStyle(canvas).getPropertyValue('--muted');
  for (let tick = 0; tick <= 4; tick++) {
    const y = 8 + chartHeight * tick / 4;
    ctx.fillText(number(max * (1 - tick / 4) / 3600) + ' h', 0, y + 4);
    ctx.beginPath(); ctx.moveTo(40, y); ctx.lineTo(width, y); ctx.stroke();
  }
  ctx.fillStyle = '#2182dc';
  days.forEach((day, i) => {
    if (day.time === null) return;
    const h = chartHeight * day.time / max;
    ctx.fillRect(42 + i * step + step * .14, 8 + chartHeight - h, Math.max(1, step * .72), h);
  });
  ctx.strokeStyle = '#17a991';
  ctx.lineWidth = 2;
  ctx.beginPath();
  let started = false;
  days.forEach((_, i) => {
    const avg = mean(days.slice(Math.max(0, i - 6), i + 1).map(day => day.time).filter(value => value !== null));
    if (avg === null) { started = false; return; }
    const x = 42 + (i + .5) * step, y = 8 + chartHeight * (1 - avg / max);
    if (started) ctx.lineTo(x, y); else ctx.moveTo(x, y);
    started = true;
  });
  ctx.stroke();
  ctx.fillStyle = getComputedStyle(canvas).getPropertyValue('--muted');
  for (let i = 0; i < days.length; i += Math.max(1, Math.ceil(days.length / Math.max(1, width / 65)))) {
    ctx.fillText(days[i].day.slice(5), 42 + i * step, height - 3);
  }
  canvas.setAttribute('aria-label', 'زمان تمرکز روزانه، ' + number(report.recorded.length) + ' روز دارای داده');
}

function timeline(rowsInRange, first, last) {
  const period = Number($('timeline-period').value);
  const grid = el('div', '', period === 1 ? 'timeline-grid single' : 'timeline-grid');
  const axis = el('div', '', 'timeline-axis');
  for (const hour of ['00:00', '06:00', '12:00', '18:00', '24:00']) axis.append(el('span', hour));
  grid.append(axis);
  let found = false;
  for (let offset = 1 - period; offset <= 0; offset++) {
    const day = moveDay(last, offset), view = dayView(rowsInRange, day);
    const column = el('div'), label = el('div', day.slice(5), 'timeline-date'), block = el('div', '', 'timeline-day');
    column.append(label, block);
    grid.append(column);
    if (day < first) continue;
    for (const segment of view.parts) {
      found = true;
      const style = segment.part.kind === 'pause' ? 'pause' : segment.row.mode;
      const button = el('button', '', style);
      const duration = view.last - view.first;
      button.type = 'button';
      button.style.top = (segment.start - view.first) / duration * 100 + '%';
      button.style.height = (segment.end - segment.start) / duration * 100 + '%';
      button.title = clockAt(segment.start) + ' · ' + (style === 'pause' ? 'وقفه' : segment.row.context.project || modeNames[segment.row.mode]);
      button.setAttribute('aria-label', button.title);
      button.onclick = () => openSession(segment.row);
      block.append(button);
    }
  }
  $('timeline').replaceChildren(grid);
  $('timeline-empty').hidden = found;
}

function bars(id, values, show = minutes, ceiling = 1) {
  const max = Math.max(ceiling, ...values.map((entry) => entry[1]));
  const items = values.map(([label, value]) => {
    const row = el('div', '', 'bar'), track = el('div', '', 'bar-track'), fill = el('i');
    fill.style.width = value / max * 100 + '%';
    track.append(fill);
    row.append(el('div', label, 'bar-label'), track, el('span', show(value)));
    return row;
  });
  $(id).replaceChildren(...items);
}

function intelligence(report, first, last) {
  const { bins, qualityByPeriod } = hourly(report.selected, first, last);
  const max = Math.max(1, ...bins.flat().map(bin => bin.focus));
  const dayLabels = ['ش', 'ی', 'د', 'س', 'چ', 'پ', 'ج'];
  const heading = el('div', '', 'heat-row');
  heading.append(el('span'), ...bins[0].map((_, index) => el('span', index % 3 === 0 ? String(index) : '')));
  $('heat').replaceChildren(heading, ...bins.map((binsForDay, day) => {
    const row = el('div', '', 'heat-row');
    row.append(el('span', dayLabels[day]), ...binsForDay.map((bin, hour) => {
      const cell = el('span', '', 'cell');
      if (bin.focus) cell.style.background = 'rgba(27,126,217,' + (0.25 + 0.75 * bin.focus / max) + ')';
      cell.title = dayLabels[day] + ' · ' + hour + ':00 · ' + (bin.focus ? minutes(bin.focus) : 'بدون ثبت');
      return cell;
    }));
    return row;
  }));
  const timeSlots = bins[0].map((_, hour) => ({
    hour,
    focus: bins.reduce((total, weekday) => total + weekday[hour].focus, 0),
    pause: bins.reduce((total, weekday) => total + weekday[hour].pause, 0),
    deep: bins.reduce((total, weekday) => total + weekday[hour].deep, 0),
    quality: new Map(bins.flatMap(day => [...day[hour].quality])),
  }));
  const insights = [];
  bars('quality-hours', timeSlots.filter(slot => slot.quality.size >= 3).map(slot => [
    String(slot.hour).padStart(2, '0') + ':00 · ' + number(slot.quality.size) + ' ارزیابی',
    mean([...slot.quality.values()]),
  ]), number, 5);
  const top = (key, title) => {
    const item = [...timeSlots].sort((a, b) => b[key] - a[key])[0];
    if (item[key]) insights.push(title + ' ' + String(item.hour).padStart(2, '0') + ':00 · ' + minutes(item[key]));
  };
  if (report.timed < 3 || report.recorded.length < 2) {
    insights.push('داده برای مقایسهٔ ساعت‌ها محدود است. ' + number(report.timed) + ' جلسهٔ زمان‌دار.');
  } else {
    top('focus', 'پرتکرارترین ساعت بر اساس زمان ثبت‌شده');
    top('deep', 'بیشترین زمان کار عمیق');
    top('pause', 'بیشترین زمان وقفه');
    const ranked = timeSlots.filter(slot => slot.quality.size >= 3).map(slot => ({
      hour: slot.hour, sample: slot.quality.size, score: mean([...slot.quality.values()]),
    })).sort((a, b) => b.score - a.score || b.sample - a.sample);
    if (ranked.length) insights.push('بالاترین کیفیت ثبت‌شده ' + ranked[0].hour + ':00 · ' + number(ranked[0].score) + ' از ۵ · ' + number(ranked[0].sample) + ' ارزیابی');
    if (qualityByPeriod.every(bucket => bucket.size >= 3)) {
      insights.push('کیفیت پیش از ظهر ' + number(mean([...qualityByPeriod[0].values()])) + ' (' + number(qualityByPeriod[0].size) +
        ' نمونه) · بعد از ظهر ' + number(mean([...qualityByPeriod[1].values()])) + ' (' + number(qualityByPeriod[1].size) + ' نمونه)');
    }
  }
  if (report.plannedCount) insights.push('اختلاف میانگین با برنامه ' + number((report.plannedActual - report.planned) / report.plannedCount / 60) + ' دقیقه · ' + number(report.plannedCount) + ' جلسه');
  if (report.recorded.length >= 3) {
    const meanDaily = report.actual / report.recorded.length;
    insights.push('ظرفیت مشاهده‌شده در روزهای دارای داده ' + minutes(meanDaily));
  }
  const weekGroups = Map.groupBy(report.recorded, ({ day }) => moveDay(day, -((new Date(day).getUTCDay() + 1) % 7)));
  const completeWeeks = [...weekGroups.values()].filter(days => days.length === 7);
  if (completeWeeks.length) insights.push('میانگین هفتگی در هفته‌های کامل ' + minutes(mean(completeWeeks.map(days => days.reduce((sum, day) => sum + day.time, 0)))) + ' · ' + number(completeWeeks.length) + ' هفته');
  if (report.comparisons.length) {
    const compare = el('details');
    compare.append(el('summary', 'مدت برنامه‌ریزی‌شده و واقعی'));
    for (const values of report.comparisons) compare.append(el('p', values.project + ' · ' + minutes(values.planned) + ' ← ' + minutes(values.actual), 'insight'));
    $('intelligence').replaceChildren(...insights.map(line => el('p', line, 'insight')), compare);
    return;
  }
  $('intelligence').replaceChildren(...insights.map(line => el('p', line, 'insight')));
}

function render() {
  if ($('dashboard').hidden) return;
  const first = $('first').value || dayAt(), last = $('last').value || dayAt();
  const maxWindow = moveDay(first, 1095);
  if (first > last || last > maxWindow) {
    status('بازهٔ تاریخ را به‌ترتیب و حداکثر برای سه سال انتخاب کنید.');
    activeReport = null;
    return;
  }
  if ($('status').textContent.startsWith('بازهٔ تاریخ')) status('');
  const query = $('search').value.toLowerCase().trim();
  const project = $('project').value, activity = $('activity').value, quality = $('quality').value;
  const filtered = rows.filter(row => (!project || row.context.project === project)
    && (!activity || row.context.activity === activity) && (!quality || String(row.context.quality) === quality)
    && (!query || [row.context.project, row.context.task, row.context.note].some(value => value?.toLowerCase().includes(query))));
  const report = summarize(filtered, first, last);
  activeReport = { filtered, first, last, report };
  cards(report);
  drawTrend(report);
  timeline(report.selected, first, last);
  intelligence(report, first, last);
  bars('areas', report.areas.map(([name, value]) => [areaNames[name] || name, value]));
  bars('projects', [...report.courses, ...report.projects].slice(0, 12).map(([name,value]) => [areaNames[name] || name,value]));
  const lengths = report.lengths.map(value => value / 60);
  bars('distribution', lengths.length ? [[0, 25], [25, 45], [45, 60], [60, 90], [90, Infinity]].map(([low, high]) => [
    high === Infinity ? '۹۰ دقیقه و بیشتر' : number(low) + ' تا ' + number(high) + ' دقیقه',
    lengths.filter(value => value >= low && value < high).length,
  ]) : [], number);
  $('history').replaceChildren(...report.selected.map(row => {
    const tr = el('tr'), firstPart = ranges(row)[0], details = el('button', 'باز کردن');
    const clock = firstPart ? clockAt(firstPart.start) : 'بدون ساعت';
    details.onclick = () => openSession(row);
    for (const value of [row.day + ' · ' + clock, row.context.project || row.context.task || '—', modeNames[row.mode],
      minutes(row.actual), row.planned ? minutes(row.planned) : '—', number(row.context.quality)]) tr.append(el('td', value));
    tr.append(el('td'));
    tr.lastChild.append(details);
    return tr;
  }));
  $('history-empty').hidden = report.selected.length > 0;
  $('record-count').textContent = number(report.selected.length) + ' جلسه';
}

function openSession(row = null) {
  selected = row;
  sessionForm.reset();
  const manual = !row || row.mode === 'manual';
  $('session-title').textContent = row ? 'جزئیات جلسه' : 'ثبت دستی';
  $('session-description').textContent = row
    ? [row.day, modeNames[row.mode], minutes(row.actual), 'وقفه ' + minutes(pause(row)), number(ranges(row, 'pause').length) + ' وقفه'].join(' · ')
    : 'مدت جلسه یا هر دو ساعت شروع و پایان را وارد کنید. ساعت به وقت تهران است.';
  $('manual-fields').hidden = !manual || !local;
  $('edit-actions').hidden = !local;
  $('delete').hidden = !row;
  const parts = row ? ranges(row) : [];
  field(sessionForm, 'day').value = row?.day || dayAt();
  field(sessionForm, 'day').required = manual && local;
  field(sessionForm, 'minutes').value = row && !parts.length ? row.actual / 60 : '';
  field(sessionForm, 'start').value = parts.length ? clockAt(parts[0].start) : '';
  field(sessionForm, 'end').value = parts.length ? clockAt(parts.at(-1).end) : '';
  for (const key of ['area', 'project', 'task', 'activity', 'quality', 'energy', 'outcome', 'note']) {
    const control = field(sessionForm, key);
    control.value = row?.context[key] ?? '';
    control.disabled = !local;
  }
  $('session-error').textContent = '';
  $('session-dialog').showModal();
}
$('new').onclick = () => openSession();
for (const dialog of document.querySelectorAll('dialog')) dialog.querySelector('.close').onclick = () => dialog.close();
sessionForm.onsubmit = async (event) => {
  event.preventDefault();
  if (!local) return;
  const fields = Object.fromEntries(new FormData(sessionForm));
  const { day, minutes, start, end, ...context } = fields;
  try {
    await localData({ action: !selected || selected.mode === 'manual' ? 'manual' : 'context',
      id: selected?.id, day, minutes, start, end, context });
    $('session-dialog').close();
    await refresh();
  } catch (error) { $('session-error').textContent = error.message; }
};
$('delete').onclick = async () => {
  if (!selected || !local || !confirm('جلسه حذف شود؟')) return;
  try {
    await localData({ action: 'delete', id: selected.id });
    $('session-dialog').close();
    await refresh();
  } catch (error) { $('session-error').textContent = error.message; }
};

$('categories').onclick = () => {
  categoryForm.reset();
  resetOptions(field(categoryForm, 'previous'), categories.map(item => [item.name, item.name]), 'دستهٔ جدید');
  field(categoryForm, 'previous').value = '';
  $('category-error').textContent = '';
  $('category-dialog').showModal();
};
field(categoryForm, 'previous').onchange = (event) => {
  const item = categories.find(item => item.name === event.target.value);
  field(categoryForm, 'name').value = item?.name || '';
  field(categoryForm, 'area').value = item?.area || '';
  field(categoryForm, 'enabled').checked = item ? Boolean(item.enabled) : true;
};
categoryForm.onsubmit = async (event) => {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(categoryForm));
  try {
    await localData({ ...data, action: 'category', enabled: Boolean(data.enabled) });
    $('category-dialog').close();
    await refresh();
  } catch (error) { $('category-error').textContent = error.message; }
};

async function copyReport(days) {
  if (!activeReport) return;
  try {
    const { filtered, last } = activeReport;
    await navigator.clipboard.writeText(markdown(filtered, moveDay(last, 1 - days), last));
    status('گزارش کپی شد.', true);
  } catch { status('کپی گزارش ممکن نبود. از دانلود Markdown استفاده کنید.', true); }
}
$('copy-daily').onclick = () => copyReport(1);
$('copy-weekly').onclick = () => copyReport(7);
$('export').onclick = () => {
  if (!activeReport) return;
  const { filtered, first, last, report } = activeReport;
  const format = $('format').value;
  let content, extension;
  if (format === 'json') {
    content = JSON.stringify({ timezone: tz, from: first, to: last, sessions: report.selected }, null, 2);
    extension = 'json';
  } else if (format === 'md') {
    content = markdown(filtered, first, last);
    extension = 'md';
  } else {
    content = format === 'raw' ? rawCsv(report.selected) : summaryCsv(filtered, first, last, format === 'weekly');
    extension = 'csv';
  }
  const url = URL.createObjectURL(new Blob([content], { type: 'text/plain;charset=utf-8' }));
  const link = el('a');
  link.href = url;
  link.download = 'focus-' + format + '-' + first + '-' + last + '.' + extension;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
};
$('timeline-period').onchange = () => { if (activeReport) timeline(activeReport.report.selected, activeReport.first, activeReport.last); };
window.addEventListener('resize', () => { if (activeReport) drawTrend(activeReport.report); });
preset(7);
showLogin();
refresh();
