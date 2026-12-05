import { boundary, clockAt, dayAt, moveDay } from './analytics.js';

const $ = id => document.getElementById(id);
const tokenKey = 'focus-tracker-key';
const fragment = new URLSearchParams(location.hash.slice(1));
const token = fragment.get('key') || sessionStorage.getItem(tokenKey) || '';
if (location.hash) history.replaceState(null, '', location.pathname);
if (token) sessionStorage.setItem(tokenKey, token);
const number = new Intl.NumberFormat('fa-IR', { maximumFractionDigits: 2 });
const fa = value => number.format(value);
const dayInput = new Intl.DateTimeFormat('sv-SE', { timeZone: 'Asia/Tehran', dateStyle: 'short' });
const clockInput = new Intl.DateTimeFormat('en-GB', { timeZone: 'Asia/Tehran', hour: '2-digit',
  minute: '2-digit', second: '2-digit', hourCycle: 'h23' });
const editor = $('editor');
const editorFields = $('editor-fields');
let data, fields, kinds, parents, report, formType, editing, requested = 0;
const tableNames = {
  focus_sessions: 'جلسات تمرکز', focus_segments: 'بازه‌های تمرکز', daily_checkins: 'وضعیت روزانه',
  session_checkins: 'وضعیت پیش و پس از جلسه', context_events: 'رویدادها', event_categories: 'دسته‌های رویداد',
  agent_runs: 'اجراهای Codex', daily_summary: 'خلاصهٔ روزانه', weekly_summary: 'خلاصهٔ هفتگی', projects: 'پروژه‌ها',
  phases: 'فازها', work_packages: 'بسته‌های کاری', tasks: 'وظایف', categories: 'دسته‌های تمرکز',
};
const formNames = { daily: 'وضعیت روزانه', pre: 'وضعیت پیش از جلسه', post: 'وضعیت پس از جلسه',
  event: 'ثبت رویداد', event_category: 'دستهٔ سفارشی رویداد', work: 'پروژه یا وظیفه',
  agent: 'اجرای Codex', link: 'اتصال جلسه به کار' };
const lanes = { personal: 'تمرکز', work: 'کار', context: 'رویداد', agent: 'Codex' };
const kindLabels = { pause: 'وقفه', focus: 'تمرکز', planned: 'برنامه', actual: 'واقعی', run: 'اجرای Codex', sleep: 'خواب' };

function el(tag, text = '', className = '') {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}

function status(message) {
  $('status').hidden = !message;
  $('status').textContent = message;
}

async function request(change, as = 'json') {
  if (!token) throw new Error('مرکز داده را از برنامهٔ ویندوز باز کنید.');
  const headers = { Authorization: 'Bearer ' + token };
  if (change) headers['Content-Type'] = 'application/json';
  const response = await fetch('/focus/api/performance', {
    headers, method: change ? 'POST' : 'GET', cache: 'no-store', redirect: 'error',
    body: change ? JSON.stringify(change) : undefined,
  });
  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.error || 'عملیات انجام نشد.');
  }
  if (as === 'blob') return response.blob();
  if (as === 'text') return response.text();
  return response.json();
}

function go(view) {
  for (const section of document.querySelectorAll('.view')) section.hidden = section.id !== view;
  for (const button of document.querySelectorAll('[data-view]')) {
    if (button.dataset.view === view) button.setAttribute('aria-current', 'page');
    else button.removeAttribute('aria-current');
  }
  status('');
}

function timestamp(epoch) {
  return epoch === null || epoch === undefined ? '' : dayInput.format(epoch * 1000) + 'T' + clockInput.format(epoch * 1000);
}

function showChoice(control, options, selection, empty = '—') {
  control.replaceChildren(new Option(empty, ''), ...options.map(([value, name]) => new Option(name, value)));
  control.value = selection ?? '';
}

function input(name, spec, value, options) {
  const wrap = el('label', spec.label, spec.type === 'textarea' ? 'wide' : '');
  const kind = spec.type;
  const widget = el(kind === 'choice' || kind === 'score' ? 'select' : kind === 'textarea' ? 'textarea' : 'input');
  widget.name = name;
  if (kind === 'choice' || kind === 'score') {
    const choices = options || Object.entries(spec.choices || { 1:'۱', 2:'۲', 3:'۳', 4:'۴', 5:'۵' });
    showChoice(widget, choices, value);
  } else {
    if (kind !== 'textarea') widget.type = kind === 'datetime' ? 'datetime-local' : (kind === 'integer' ? 'number' : kind);
    widget.value = kind === 'datetime' && typeof value === 'number' ? timestamp(value) : value ?? '';
    if (spec.min !== undefined) widget.min = spec.min;
    if (spec.max !== undefined) widget.max = spec.max;
    if (kind === 'integer' || kind === 'datetime') widget.step = 1;
    if (kind === 'number') widget.step = 'any';
    if (kind === 'datetime' || kind === 'date' || kind === 'number') widget.dir = 'ltr';
    if (kind === 'text') widget.maxLength = 300;
    if (kind === 'textarea') { widget.rows = 3; widget.maxLength = 2000; }
  }
  widget.required = Boolean(spec.required);
  wrap.append(widget);
  editorFields.append(wrap);
  return widget;
}

const choice = (label, required = false) => ({ label, type: 'choice', required });
const simple = (label, type = 'text', required = false) => ({ label, type, required });

function workPath(item) {
  const list = [item.name];
  let next = item.parent_id;
  while (next) {
    const node = data.work_items.find(row => row.id === next);
    if (!node) break;
    list.unshift(node.name);
    next = node.parent_id;
  }
  return list.join(' › ');
}
const workChoices = () => data.work_items.map(row => [row.id, workPath(row)]);
const sessionChoices = () => data.sessions.map(row => [row.id,
  [row.day, row.context.project || row.context.task || 'تمرکز', fa(row.actual / 60) + ' دقیقه'].join(' · ')]);

function editorOpen(kind, row = {}) {
  if (!data) return;
  formType = kind;
  editing = row.id || null;
  $('editor-title').textContent = formNames[kind];
  $('editor-error').textContent = '';
  $('remove').hidden = !editing || ['event_category', 'link'].includes(kind);
  editorFields.replaceChildren();
  if (kind === 'daily') input('day', simple('تاریخ تهران', 'date', true), row.day || dayAt());
  if (kind === 'pre' || kind === 'post' || kind === 'link') {
    const sessions = input('session_id', choice('جلسه', true), row.session_id, sessionChoices());
    if (kind === 'link') {
      const current = data.session_work.find(item => item.session_id === sessions.value);
      const work = input('work_id', choice('کار مرتبط'), current?.work_id, workChoices());
      sessions.onchange = () => { work.value = data.session_work.find(item => item.session_id === sessions.value)?.work_id || ''; };
    }
  }
  if (kind === 'event') {
    input('category_id', choice('دسته', true), row.category_id, data.event_categories.map(item => [item.id, item.name]));
    input('occurred_at', simple('زمان تهران', 'datetime'), row.occurred_at ?? Math.floor(Date.now()/1000));
  }
  if (kind === 'event_category') input('name', simple('نام دستهٔ تازه', 'text', true));
  if (kind === 'work') {
    input('name', simple('عنوان', 'text', true), row.name);
    const level = input('kind', choice('سطح ساختار', true), row.kind || 'project', Object.entries(kinds));
    const parent = input('parent_id', choice('سطح بالادستی'), row.parent_id);
    const updateParent = () => {
      const selection = parent.value || row.parent_id;
      const expected = parents[level.value];
      showChoice(parent, data.work_items.filter(item => item.kind === expected).map(item => [item.id, workPath(item)]), selection);
      parent.required = Boolean(expected);
      parent.parentElement.hidden = !expected;
    };
    level.disabled = Boolean(editing);
    level.onchange = updateParent;
    updateParent();
  }
  if (kind === 'agent') {
    input('work_id', choice('کار مرتبط'), row.work_id, workChoices());
    input('day', simple('تاریخ در نبود ساعت شروع', 'date'), row.day || dayAt());
  }
  for (const [key, spec] of Object.entries(fields[kind] || {})) input('field:' + key, spec, row[key]);
  editor.showModal();
}

function recordRow(title, note, open) {
  const row = el('div', '', 'record');
  const label = el('div');
  label.append(el('strong', title), el('small', note));
  const openButton = el('button', 'جزئیات');
  openButton.onclick = open;
  row.append(label, openButton);
  return row;
}

function fillList(id, rows, empty) {
  $(id).replaceChildren(...(rows.length ? rows : [el('p', empty)]));
}

function showRecords() {
  const category = Object.fromEntries(data.event_categories.map(row => [row.id, row.name]));
  const observations = [
    ...data.checkins.map(row => [formNames[row.kind], row.day, row.kind, row]),
    ...data.context_events.map(row => [category[row.category_id] || 'رویداد', timestamp(row.occurred_at).replace('T', ' '), 'event', row]),
  ].sort((a, b) => b[1].localeCompare(a[1]));
  fillList('observations', observations.map(([title, when, form, row]) => recordRow(title, when, () => editorOpen(form, row))),
    'وضعیت یا رویدادی هنوز ثبت نشده است.');
  const work = [...data.work_items].sort((a, b) => workPath(a).localeCompare(workPath(b), 'fa'));
  fillList('work-items', work.map(row => recordRow(workPath(row), [
    kinds[row.kind], row.completion_status && fields.work.completion_status.choices[row.completion_status],
    row.execution_owner && fields.work.execution_owner.choices[row.execution_owner],
  ].filter(Boolean).join(' · '), () => editorOpen('work', row))), 'برای شروع یک پروژه ایجاد کنید.');
  const agents = [...data.agent_runs].sort((a,b) => b.day.localeCompare(a.day));
  fillList('agent-runs', agents.map(row => recordRow(row.project_task || row.agent_run_id ||
    data.work_items.find(item => item.id === row.work_id)?.name || 'Codex', row.day, () => editorOpen('agent', row))),
  'اجرای Codex هنوز ثبت نشده است.');
}

async function reload() {
  const result = await request();
  ({ data, fields, kinds, parents } = result);
  showRecords();
  await analyze();
}

function measureText(metric, suffix = '') {
  return metric.value === null ? (metric.status === 'insufficient_data' ? 'دادهٔ ناکافی' : 'نامشخص') : fa(metric.value) + suffix;
}
const sample = measure => fa(measure.samples) + ' از ' + fa(measure.eligible) + ' مشاهده';

function showMetrics(stats) {
  const items = [
    ['تمرکز شخصی', stats.focus_minutes, ' دقیقه'], ['ظرفیت روزانهٔ مشاهده‌شده', stats.focus_capacity_per_day, ' دقیقه'],
    ['ظرفیت هفتگی مشاهده‌شده', stats.focus_capacity_per_week, ' دقیقه'], ['میانگین کیفیت', stats.focus_quality, ' از ۵'],
    ['نرخ تغییر زمینه', stats.context_switch_frequency, '٪'], ['وقفه در هر ساعت تمرکز', stats.interruption_rate_per_hour, ''],
    ['اختلاف برآورد تلاش', stats.estimation_error, ' دقیقه'], ['کار بدون برنامه', stats.unplanned_work, ''],
    ['کار منتقل‌شده', stats.carryover_tasks, ''], ['تلاش انسانی هر اجرا', stats.agent_human_effort, ' دقیقه'],
    ['پذیرش اجرای اول Codex', stats.first_pass_agent_acceptance, '٪'], ['اجرای مستقل Codex', stats.independent_agent_minutes, ' دقیقه'],
  ];
  $('metrics').replaceChildren(...items.map(([name, measure, suffix]) => {
    const card = el('article', '', 'metric');
    card.append(el('span', name), el('strong', measureText(measure, suffix)), el('small', sample(measure)));
    return card;
  }));
  const counts = stats.coverage;
  $('coverage').textContent = [
    fa(counts.days_with_focus) + ' روز دارای داده از ' + fa(counts.range_days),
    fa(counts.timed_sessions) + ' جلسهٔ زمان‌دار', fa(counts.checkins) + ' ثبت وضعیت',
  ].join(' · ');
  function pattern(name, values) {
    const box = el('article', '', 'pattern');
    box.append(el('h3', name));
    if (values.length) {
      const list = el('dl');
      for (const [key, value] of values) list.append(el('dt', key), el('dd', value));
      box.append(list);
    } else box.append(el('p', 'نامشخص'));
    return box;
  }
  const groups = [
    ['کیفیت بر اساس ساعت', stats.focus_quality_by_time, ' از ۵'], ['کیفیت بر اساس محیط', stats.focus_quality_by_environment, ' از ۵'],
    ['مدت تمرکز بر اساس انرژی', stats.duration_by_energy, ' دقیقه'], ['مدت تمرکز بر اساس خواب', stats.duration_by_sleep, ' دقیقه'],
    ['تمرکز تا دو ساعت پیش یا پس از غذا', stats.duration_near_meals, ' دقیقه'], ['میانگین مدت بر اساس فعالیت', stats.duration_by_activity, ' دقیقه'],
  ];
  const entries = (group, suffix) => Object.entries(group).map(([label, m]) => [
    { before:'پیش از غذا', after:'پس از غذا' }[label] || label, measureText(m, suffix) + ' · ' + sample(m),
  ]);
  const distribution = stats.duration_distribution;
  const workNames = Object.fromEntries(data.work_items.map(row => [row.id, row.name]));
  const progress = Object.entries(stats.project_progress).map(([id, parts]) => [workNames[id] || id,
    Object.entries(parts).map(([key, count]) => (fields.work.completion_status.choices[key] || 'نامشخص') + ' ' + fa(count)).join(' · ')]);
  const outcomes = Object.entries(stats.session_outcomes).map(([label, count]) => [fields.post.completion.choices[label] || label, fa(count)]);
  $('patterns').replaceChildren(...groups.map(([name, group, suffix]) => pattern(name, entries(group, suffix))),
    pattern('توزیع مدت جلسات', distribution.samples ? [['کمتر از ۲۵ دقیقه', fa(distribution.under_25)],
      ['۲۵ تا ۵۹ دقیقه', fa(distribution['25_to_59'])], ['۶۰ دقیقه یا بیشتر', fa(distribution['60_plus'])]] : []),
    pattern('تلاش واقعی و برنامه‌ریزی‌شده', stats.effort_pairs.map(item => [workNames[item.id] || item.id,
      fa(item.actual) + ' / ' + fa(item.planned) + ' دقیقه'])),
    pattern('نتیجهٔ جلسات در بازه', outcomes),
    pattern('پیشرفت پروژه‌ها در بازه', progress));
}

function openTimeline(item) {
  const event = data.context_events.find(row => row.id === item.id);
  const work = data.work_items.find(row => row.id === item.id);
  const run = data.agent_runs.find(row => row.id === item.id);
  const checkin = data.checkins.find(row => row.id === item.id);
  if (event) editorOpen('event', event);
  else if (work) editorOpen('work', work);
  else if (run) editorOpen('agent', run);
  else if (checkin) editorOpen(checkin.kind, checkin);
  else editorOpen('link', { session_id: item.id });
}

function showTimeline(first, last) {
  if (!report) return;
  const period = Number($('timeline-days').value);
  let count = 0;
  const days = [];
  for (let offset = 1 - period; offset <= 0; offset++) {
    const day = moveDay(last, offset);
    if (day < first) continue;
    const low = boundary(day), high = boundary(moveDay(day, 1));
    const events = report.timeline.filter(item => item.start < high && (item.end ?? item.start + 1) > low);
    const block = el('section', '', 'time-day');
    const axis = el('div', '', 'time-axis');
    axis.append(...['00', '06', '12', '18', '24'].map(hour => el('span', hour + ':00')));
    block.append(el('h3', day), axis);
    for (const [lane, name] of Object.entries(lanes)) {
      const row = el('div', '', 'lane');
      const track = el('div', '', 'track');
      const occupied = [];
      for (const event of events.filter(item => item.lane === lane)) {
        const a = Math.max(event.start, low), b = Math.min(event.end || event.start, high);
        const point = b <= a;
        const visualEnd = point ? a + (high - low) * .014 : b;
        let level = occupied.findIndex(end => end <= a);
        if (level < 0) level = occupied.length;
        occupied[level] = visualEnd;
        const item = el('button', point ? '' : event.label, lane + ' ' + event.kind);
        item.style.left = (a - low) / (high - low) * 100 + '%';
        item.style.width = (point ? 1.4 : (b - a) / (high - low) * 100) + '%';
        item.style.top = level * 20 + 'px';
        item.title = (kindLabels[event.kind] || event.kind) + ' · ' + event.label + ' · ' + clockAt(event.start)
          + (event.end ? '–' + clockAt(event.end) : '');
        item.setAttribute('aria-label', item.title);
        item.onclick = () => openTimeline(event);
        track.append(item);
        count++;
      }
      track.style.height = Math.max(22, occupied.length * 20 + 2) + 'px';
      row.append(el('span', name, 'lane-name'), track);
      block.append(row);
    }
    days.push(block);
  }
  $('timeline').replaceChildren(...(count ? days : []));
  $('timeline-empty').hidden = Boolean(count);
}

async function analyze() {
  const first = $('first').value, last = $('last').value;
  const id = ++requested;
  try {
    const result = await request({ action: 'analyze', first, last });
    if (id !== requested) return;
    report = result;
    showMetrics(report.analytics);
    showTimeline(first, last);
  } catch (error) {
    if (id === requested) status(error.message);
  }
}

function exportRequest(override) {
  const scope = override || $('scope').value;
  const last = $('export-last').value || dayAt();
  let first = $('export-first').value;
  if (scope === 'daily') first = last;
  if (scope === 'weekly') first = moveDay(last, -6);
  if (scope === 'monthly') first = last.slice(0, 7) + '-01';
  return { action: 'export', first, last, all: scope === 'all', private: $('private').checked,
    period: scope, format: override ? 'markdown' : $('export-format').value,
    selected: [...$('csv-options').querySelectorAll('input:checked')].map(control => control.value) };
}

async function download(body, name) {
  const artifact = await request(body, 'blob');
  const url = URL.createObjectURL(artifact);
  const link = el('a');
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
function run(action) {
  return async (event) => {
    const button = event.currentTarget;
    button.disabled = true;
    try { await action(); }
    catch (error) { status(error.message); }
    finally { button.disabled = false; }
  };
}

for (const item of document.querySelectorAll('[data-view]')) item.onclick = () => go(item.dataset.view);
for (const item of document.querySelectorAll('[data-form]')) item.onclick = () => editorOpen(item.dataset.form);
$('analyze').onclick = () => { status(''); analyze(); };
$('timeline-days').onchange = () => { if (report) showTimeline(report.analytics.range.first, report.analytics.range.last); };
$('close').onclick = () => editor.close();
$('record-form').onsubmit = async (event) => {
  event.preventDefault();
  const button = event.submitter;
  button.disabled = true;
  try {
    const body = { action: 'save', form: formType, id: editing, fields: {} };
    for (const [key, value] of new FormData(event.currentTarget)) {
      if (key.startsWith('field:')) body.fields[key.slice(6)] = value;
      else body[key] = value;
    }
    if (formType === 'work' && editing) body.kind = event.currentTarget.elements.kind.value;
    await request(body);
    editor.close();
    await reload();
  } catch (error) { $('editor-error').textContent = error.message; }
  finally { button.disabled = false; }
};
$('remove').onclick = async () => {
  if (!editing || !confirm('رکورد حذف شود؟')) return;
  try {
    await request({ action:'delete', form:formType, id:editing });
    editor.close();
    await reload();
  } catch (error) { $('editor-error').textContent = error.message; }
};

for (const [key, name] of Object.entries(tableNames)) {
  const label = el('label', '', 'checkbox');
  const check = el('input');
  check.type = 'checkbox';
  check.checked = true;
  check.value = key;
  label.append(check, el('span', name));
  $('csv-options').append(label);
}
$('scope').onchange = () => {
  $('export-first-label').hidden = $('scope').value !== 'custom';
  $('export-last-label').hidden = $('scope').value === 'all';
  if (['daily', 'weekly', 'monthly'].includes($('scope').value)) $('export-format').value = 'markdown';
  $('export-format').onchange();
};
$('export-format').onchange = () => { $('csv-tables').hidden = $('export-format').value !== 'csv'; };
$('download').onclick = run(async () => {
  const body = exportRequest();
  const extension = { csv:'zip', json:'json', markdown:'md' }[body.format];
  await download(body, 'focus-' + body.period + '-' + (body.all ? dayAt() : body.last) + '.' + extension);
  status('خروجی آماده شد.');
});
for (const scope of ['daily', 'weekly']) $('copy-' + scope).onclick = run(async () => {
  const text = await request(exportRequest(scope), 'text');
  await navigator.clipboard.writeText(text);
  status('گزارش کپی شد.');
});
$('backup').onclick = run(async () => {
  if (!confirm('پشتیبان کامل شامل اطلاعات شخصی است. آن را دانلود می‌کنید؟')) return;
  await download({ action:'backup' }, 'focus-backup-' + dayAt() + '.sqlite');
  status('پشتیبان کامل آماده شد.');
});
$('first').value = $('export-first').value = moveDay(dayAt(), -6);
$('last').value = $('export-last').value = dayAt();
reload().catch(error => status(error.message));
