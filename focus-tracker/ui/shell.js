import { dayAt } from './analytics.js';

const $ = id => document.getElementById(id);
const fragment = new URLSearchParams(location.hash.slice(1));
const floating = fragment.has('float');
const token = fragment.get('key') || sessionStorage.getItem('focus-tracker-key') || '';
if (location.hash) history.replaceState(null, '', location.pathname);
if (token) sessionStorage.setItem('focus-tracker-key', token);
const api = '/focus/api/desktop';
const numerals = new Intl.NumberFormat('fa-IR', { useGrouping: false, minimumIntegerDigits: 2 });
const fa = new Intl.NumberFormat('fa-IR');
let current, mode = 'timer', duration = 1500, metadata, syncing = false, renderedPost, flashTimer;
let submitSheet, dismissSheet;
const sheet = $('sheet');
const labels = {
  area:'حوزه', project:'پروژه یا درس', task:'موضوع', activity:'نوع فعالیت', quality:'کیفیت',
  energy:'انرژی', outcome:'نتیجه', note:'یادداشت',
};
const statusLines = { running:'در حال تمرکز', paused:'در مکث', review:'جلسه در انتظار بررسی است.' };

function element(tag, text = '', className = '') {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

async function request(body) {
  const headers = { Authorization: 'Bearer ' + token };
  if (body) headers['Content-Type'] = 'application/json';
  const response = await fetch(api, { headers, cache:'no-store', redirect:'error',
    method:body ? 'POST' : 'GET', body:body ? JSON.stringify(body) : undefined });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || 'عملیات انجام نشد.');
  return result;
}
const command = (action, data) => request({ action, ...data });

function notice(message) {
  if (floating) {
    if (message) $('float-view').title = message;
    return;
  }
  clearTimeout(flashTimer);
  $('notice').textContent = message;
  $('notice').hidden = !message;
  if (message) flashTimer = setTimeout(() => { $('notice').hidden = true; }, 5400);
}

function showClock(id, value, extra, status) {
  const box = $(id);
  const minutes = Math.floor(value / 60);
  const seconds = value % 60;
  box.querySelector('[data-minutes]').textContent = numerals.format(minutes);
  box.querySelector('[data-seconds]').textContent = numerals.format(seconds);
  box.querySelector('.overtime').hidden = !extra;
  box.classList.toggle('paused', status === 'paused' || status === 'review');
  box.setAttribute('aria-label', fa.format(minutes) + ' دقیقه و ' + fa.format(seconds) + ' ثانیه');
}

function changeIcon(button, icon) {
  button.querySelector('use').setAttribute('href', '#i-' + icon);
}

function render() {
  const row = current?.session;
  const status = row?.status;
  const clockMode = row?.mode || mode;
  const remaining = clockMode === 'timer' ? (row?.planned ?? duration) - (row?.actual ?? 0) : row?.actual ?? 0;
  document.documentElement.dataset.mode = current?.dark === false ? 'light' : 'dark';
  showClock(floating ? 'float-readout' : 'main-readout', Math.abs(remaining), remaining < 0, status);
  if (floating) {
    const running = status === 'running';
    const pause = $('float-pause');
    changeIcon(pause, running ? 'pause' : 'play');
    pause.title = running ? 'مکث' : 'ادامه';
    pause.setAttribute('aria-label', pause.title);
    return;
  }
  $('today').textContent = current ? fa.format(Math.floor(current.today / 60)) + ' دقیقه' : '—';
  $('subtitle').textContent = statusLines[status] || 'برای یک جلسهٔ تازه آماده‌اید.';
  for (const button of document.querySelectorAll('[data-mode]')) {
    if (button.tagName !== 'BUTTON') continue;
    button.disabled = Boolean(row);
    button.setAttribute('aria-pressed', button.dataset.mode === clockMode);
  }
  for (const button of document.querySelectorAll('[data-preset]')) button.setAttribute('aria-pressed', Number(button.dataset.preset) * 60 === duration);
  $('presets').hidden = clockMode !== 'timer' || Boolean(row);
  $('main-stop').hidden = $('reset').hidden = !row;
  const start = $('start');
  start.disabled = !row && !current?.ready;
  start.querySelector('span').textContent = status === 'running' ? 'مکث' : row ? 'ادامه' : 'شروع';
  changeIcon(start, status === 'running' ? 'pause' : 'play');
}

async function refresh() {
  if (syncing) return;
  syncing = true;
  try {
    current = await request();
    render();
    if (!floating && current.pending_post && !sheet.open && renderedPost !== current.pending_post) {
      renderedPost = current.pending_post;
      await openObservation('post', current.pending_post);
    }
  } catch (error) {
    notice(error.message);
  } finally { syncing = false; }
}

function run(button, callback) {
  button.onclick = async () => {
    if (button.disabled) return;
    button.disabled = true;
    try { await callback(); }
    catch (error) { notice(error.message); }
    finally {
      button.disabled = false;
      if (button === $('start')) render();
    }
  };
}

function fieldsArea(parent) {
  const group = element('div', '', 'fields');
  parent.append(group);
  return group;
}

function control(parent, name, spec, value) {
  const type = spec.type || 'text';
  const wrapper = element('label', spec.label, spec.wide || type === 'textarea' ? 'wide' : '');
  const input = element(type === 'choice' || type === 'score' ? 'select' : type === 'textarea' ? 'textarea' : 'input');
  input.name = name;
  if (input.tagName === 'SELECT') {
    const choices = spec.choices || Object.fromEntries([1, 2, 3, 4, 5].map(n => [String(n), fa.format(n)]));
    if (!spec.noBlank) input.append(new Option('—', ''));
    for (const [key,label] of Object.entries(choices)) input.append(new Option(label, key));
  } else if (input.tagName === 'INPUT') {
    input.type = { integer:'number', number:'number', datetime:'datetime-local' }[type] || type;
    if (type !== 'text') input.dir = 'ltr';
    if (spec.min !== undefined) input.min = spec.min;
    if (spec.max !== undefined) input.max = spec.max;
    if (type === 'number') input.step = 'any';
    if (type === 'password') input.autocomplete = 'off';
    if (spec.list) input.setAttribute('list', spec.list);
    if (spec.placeholder) input.placeholder = spec.placeholder;
  } else input.rows = 2;
  if (type === 'datetime' && typeof value === 'number') {
    const time = new Intl.DateTimeFormat('sv-SE', { timeZone:'Asia/Tehran', dateStyle:'short', timeStyle:'short' });
    value = time.format(value * 1000).replace(' ', 'T');
  }
  if (value !== undefined && value !== null) input.value = value;
  input.required = Boolean(spec.required);
  wrapper.append(input);
  parent.append(wrapper);
  return input;
}

function disclosure(parent, title) {
  const details = element('details');
  details.append(element('summary', title));
  parent.append(details);
  return details;
}

function sheetOpen({ title, hint = '', finish = 'ذخیره', cancel = 'انصراف', build, save, dismiss }) {
  $('quick-menu').hidden = true;
  $('more').setAttribute('aria-expanded', 'false');
  $('sheet-title').textContent = title;
  $('sheet-hint').textContent = hint;
  $('sheet-hint').hidden = !hint;
  $('sheet-save').textContent = finish;
  $('sheet-cancel').textContent = cancel;
  $('sheet-error').hidden = true;
  $('sheet-fields').replaceChildren();
  $('sheet-fields').scrollTop = 0;
  build($('sheet-fields'));
  submitSheet = save;
  dismissSheet = dismiss;
  if (!sheet.open) sheet.showModal();
}

function sheetError(error) {
  $('sheet-error').textContent = error.message || String(error);
  $('sheet-error').hidden = false;
}

async function dismiss() {
  const callback = dismissSheet;
  sheet.close();
  if (callback) {
    try { await callback(); }
    catch (error) { notice(error.message); }
  }
}

$('sheet-close').onclick = $('sheet-cancel').onclick = dismiss;
sheet.oncancel = (event) => { event.preventDefault(); dismiss(); };
$('sheet-form').onsubmit = async (event) => {
  event.preventDefault();
  const button = $('sheet-save');
  button.disabled = true;
  $('sheet-error').hidden = true;
  try {
    const bag = Object.fromEntries(new FormData(event.currentTarget));
    await submitSheet(bag);
    sheet.close();
    await refresh();
  } catch (error) { sheetError(error); }
  finally { button.disabled = false; }
};

async function meta() {
  metadata = await command('meta');
  return metadata;
}

async function startSession(pre) {
  const response = await command('begin', { mode, seconds:duration, pre });
  if (response.warning) notice(response.warning);
  await refresh();
}

async function pause() {
  const response = await command('pause');
  if (response.confirm && confirm('جلسهٔ متوقف‌شده با زمان ثبت‌شده ادامه پیدا کند؟')) {
    await command('pause', { confirm:true });
  }
  await refresh();
}

async function stop() {
  const response = await command('finish');
  if (response.confirm && confirm('فقط زمان مطمئن ثبت‌شده ذخیره شود؟')) {
    await command('finish', { confirm:true });
  }
  await refresh();
}

function detailFields(parent, data, values = {}, keys = Object.keys(labels)) {
  const grid = fieldsArea(parent);
  const projectList = element('datalist');
  projectList.id = 'tracker-projects';
  projectList.append(...data.project_categories.map(item => new Option(item.name, item.name)));
  for (const key of keys) {
    const choices = data.choices[key];
    const spec = { label:labels[key] };
    if (choices) {
      spec.type = 'choice';
      spec.choices = Object.fromEntries(choices.map(k => [k, data.labels[k] || k]));
    }
    if (key === 'project') spec.list = projectList.id;
    if (key === 'quality' || key === 'energy') spec.type = 'score';
    if (key === 'note') spec.type = 'textarea';
    control(grid, 'field:' + key, spec, values[key]);
  }
  grid.append(projectList);
}
function getFields(values) {
  return Object.fromEntries(Object.entries(values).filter(([key]) => key.startsWith('field:')).map(([key,value]) => [key.slice(6), value]));
}

async function openObservation(kind, sessionId) {
  const data = await meta();
  const pre = kind === 'pre';
  const post = kind === 'post';
  const event = kind === 'event';
  const short = ['mood', 'energy', 'mental_clarity', 'fatigue', 'notes'];
  const options = Object.entries(data.forms[kind]);
  sheetOpen({
    title: { daily:'وضعیت امروز', pre:'پیش از شروع', post:'پس از جلسه', event:'ثبت رویداد' }[kind],
    hint: event ? 'زمان ثبت به‌صورت خودکار ذخیره می‌شود.' : 'فقط مواردی را که می‌خواهید ثبت کنید.',
    finish:pre ? 'ذخیره و شروع' : 'ذخیره', cancel:event ? 'انصراف' : 'رد کردن',
    build(parent) {
      const area = fieldsArea(parent);
      if (event) control(area, 'category_id', { label:'دسته', type:'choice', required:true, wide:true,
        choices:Object.fromEntries(data.event_categories.map(item => [item.id, item.name])) });
      const hasAdvanced = ['daily','pre'].includes(kind);
      const values = kind === 'daily' ? data.daily : {};
      for (const [name, spec] of options.filter(([name]) => !hasAdvanced || short.includes(name))) {
        control(area, 'field:' + name, spec, values[name]);
      }
      if (hasAdvanced) {
        const advanced = fieldsArea(disclosure(parent, 'خواب و شرایط محیط'));
        for (const [name,spec] of options.filter(([name]) => !short.includes(name))) control(advanced, 'field:' + name, spec, values[name]);
      }
    },
    save: async (values) => {
      if (pre) await startSession(getFields(values));
      else await command('observe', { kind, session_id:sessionId, category_id:values.category_id, fields:getFields(values) });
    },
    dismiss:pre ? () => startSession() : post ? () => command('skip_post') : undefined,
  });
}

function toggleSetting(parent, key, caption, enabled) {
  const label = element('label', caption, 'setting');
  const box = element('input');
  box.type = 'checkbox';
  box.name = key;
  box.checked = enabled;
  label.append(box);
  parent.append(label);
}
function externalButton(parent, caption, callback) {
  const button = element('button', caption, 'secondary');
  button.type = 'button';
  button.onclick = async () => {
    try { await callback(); }
    catch (error) { sheetError(error); }
  };
  parent.append(button);
}

async function settings() {
  const data = await meta();
  const prefs = data.prefs;
  const toggles = {
    dark:'ظاهر تیره', startup:'اجرا هنگام ورود به ویندوز', top:'پنجرهٔ اصلی همیشه روی صفحه',
    sound:'صدای پایان تایمر', notify:'اعلان پایان تایمر', ask_pre:'پرسش قبل از شروع', ask_post:'پرسش بعد از پایان',
    session_sync:'همگام‌سازی تاریخچهٔ تمرکز',
  };
  sheetOpen({
    title:'تنظیمات',
    build(parent) {
      for (const key of ['dark','startup','top']) toggleSetting(parent, key, toggles[key], prefs[key]);
      control(parent, 'goal', { label:'هدف روزانه به دقیقه', type:'integer', min:0, max:1440 }, prefs.goal || '');
      const reminders = element('div', '', 'settings-group');
      for (const key of ['sound','notify','ask_pre','ask_post']) toggleSetting(reminders, key, toggles[key], prefs[key]);
      disclosure(parent, 'صدا و یادآوری').append(reminders);
      const storage = element('div', '', 'settings-group');
      toggleSetting(storage, 'session_sync', toggles.session_sync, prefs.session_sync);
      control(storage, 'web_key', { label:'کلید وب', type:'password',
        placeholder:prefs.has_key ? 'کلید ذخیره شده است' : 'در صورت نیاز وارد کنید' });
      const web = element('div', '', 'inline-actions');
      externalButton(web, 'کپی کلید', async () => {
        const { key } = await command('key');
        if (!key) throw new Error('هنوز کلیدی ذخیره نشده است.');
        await navigator.clipboard.writeText(key);
        notice('کلید کپی شد.');
      });
      externalButton(web, 'داشبورد وب', () => command('site'));
      const backup = element('div', '', 'inline-actions');
      externalButton(backup, 'گرفتن پشتیبان', async () => {
        if (!(await command('backup')).cancelled) notice('پشتیبان ذخیره شد.');
      });
      externalButton(backup, 'بازیابی پشتیبان', async () => {
        if (confirm('تاریخچه با نسخهٔ پشتیبان جایگزین شود؟') && !(await command('restore')).cancelled) notice('پشتیبان بازیابی شد.');
      });
      storage.append(web, backup);
      disclosure(parent, 'همگام‌سازی و پشتیبان').append(storage);
    },
    save: (values) => command('settings', { prefs: {
      ...Object.fromEntries(Object.keys(toggles).map(key => [key, values[key] === 'on'])), goal:values.goal || 0,
    }, key:values.web_key }),
  });
}

async function details() {
  const data = await meta();
  sheetOpen({ title:'جزئیات جلسه', build:parent => detailFields(parent, data, current?.session?.context || data.session_default),
    save:values => command('details', { fields:getFields(values) }) });
}

async function manual() {
  const data = await meta();
  sheetOpen({ title:'ثبت دستی', hint:'مدت جلسه، یا هر دو ساعت شروع و پایان را وارد کنید.',
    build(parent) {
      const input = fieldsArea(parent);
      control(input, 'day', { label:'تاریخ تهران', type:'date', required:true }, dayAt());
      control(input, 'minutes', { label:'مدت به دقیقه', type:'number', min:.02, max:1440 });
      control(input, 'start', { label:'ساعت شروع', type:'time' });
      control(input, 'end', { label:'ساعت پایان', type:'time' });
      detailFields(disclosure(parent, 'جزئیات اختیاری'), data, data.session_default);
    },
    save: async values => {
      await command('manual', { day:values.day, minutes:values.minutes, start:values.start, end:values.end, fields:getFields(values) });
      notice('جلسه ثبت شد.');
    },
  });
}

$('main-view').hidden = floating;
$('float-view').hidden = !floating;
document.body.classList.toggle('float-window', floating);

if (floating) {
  run($('float-pause'), pause);
  run($('float-stop'), stop);
  run($('expand'), () => command('show'));
} else {
  for (const button of document.querySelectorAll('button[data-mode]')) button.onclick = () => {
    mode = button.dataset.mode;
    render();
  };
  for (const button of document.querySelectorAll('[data-preset]')) button.onclick = () => {
    duration = Number(button.dataset.preset) * 60;
    render();
  };
  $('custom').onclick = () => sheetOpen({ title:'زمان دلخواه', finish:'تنظیم زمان',
    build(parent) {
      const group = fieldsArea(parent);
      control(group, 'minutes', { label:'دقیقه', type:'integer', min:0, max:1440, required:true }, Math.floor(duration / 60));
      control(group, 'seconds', { label:'ثانیه', type:'integer', min:0, max:59, required:true }, duration % 60);
    },
    save: values => {
      const seconds = Number(values.minutes) * 60 + Number(values.seconds);
      if (seconds < 1 || seconds > 86400) throw new Error('زمان را بین ۱ ثانیه و ۲۴ ساعت وارد کنید.');
      duration = seconds;
      render();
    },
  });
  run($('start'), async () => {
    if (current?.session) { await pause(); return; }
    const data = await meta();
    if (data.prefs.ask_pre) await openObservation('pre');
    else await startSession();
  });
  run($('main-stop'), stop);
  run($('reset'), async () => {
    if (confirm('جلسهٔ جاری بدون ذخیره پاک شود؟')) { await command('reset'); await refresh(); }
  });
  for (const [id, action] of [['minimize','minimize'], ['close-window','close'], ['dashboard','dashboard'], ['center','center']]) {
    run($(id), async () => {
      $('quick-menu').hidden = true;
      $('more').setAttribute('aria-expanded', 'false');
      await command(action);
    });
  }
  run($('settings'), settings);
  run($('manual'), manual);
  $('more').onclick = () => {
    $('quick-menu').hidden = !$('quick-menu').hidden;
    $('more').setAttribute('aria-expanded', String(!$('quick-menu').hidden));
  };
  for (const button of document.querySelectorAll('[data-sheet]')) run(button, () =>
    button.dataset.sheet === 'details' ? details() : openObservation(button.dataset.sheet));
}

render();
refresh();
setInterval(refresh, 450);
