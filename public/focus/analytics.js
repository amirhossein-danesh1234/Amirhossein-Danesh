export const tz = 'Asia/Tehran';
export const daySeconds = 86400;
const dayFormat = new Intl.DateTimeFormat('sv-SE', { timeZone: tz, year: 'numeric', month: '2-digit', day: '2-digit' });
const clockFormat = new Intl.DateTimeFormat('en-GB', { timeZone: tz, hour: '2-digit', minute: '2-digit', hourCycle: 'h23' });
const offsetFormat = new Intl.DateTimeFormat('en', { timeZone: tz, timeZoneName: 'longOffset' });
export const dayAt = (seconds = Date.now() / 1000) => dayFormat.format(seconds * 1000);
export const clockAt = (seconds) => clockFormat.format(seconds * 1000);
export const moveDay = (day, offset) => new Date(Date.parse(day) + offset * 86400000).toISOString().slice(0, 10);
export const ranges = (row, kind = 'focus') => row.segments.filter(segment => segment.kind === kind);
export const duration = (segments) => segments.reduce((sum, part) => sum + part.end - part.start, 0);
export const pause = (row) => duration(ranges(row, 'pause'));
export const uniqueDuration = (segments) => {
  let total = 0;
  let end = -Infinity;
  for (const [a, b] of segments.sort((x, y) => x[0] - y[0])) {
    total += Math.max(0, b - Math.max(a, end));
    end = Math.max(end, b);
  }
  return total;
};
export function boundary(day) {
  const utc = Date.parse(day);
  const localPreviousEvening = utc - 4 * 3600000;
  const zone = offsetFormat.formatToParts(localPreviousEvening).find(part => part.type === 'timeZoneName').value;
  const [, sign, hours, minutes] = /GMT([+-])(\d\d):(\d\d)/.exec(zone);
  return utc / 1000 - (sign === '+' ? 1 : -1) * (Number(hours) * 3600 + Number(minutes) * 60);
}
export function clip(rows, first, last, kind = 'focus') {
  const low = boundary(first), high = boundary(moveDay(last, 1));
  return rows.flatMap(row => ranges(row, kind).flatMap(part => part.start < high && part.end > low
    ? [[Math.max(low, part.start), Math.min(high, part.end)]] : []));
}
export function seconds(rows, first, last) {
  const loose = rows.filter(row => !ranges(row).length && first <= row.day && row.day <= last);
  return uniqueDuration(clip(rows, first, last)) + loose.reduce((sum, row) => sum + row.actual, 0);
}
export function inRange(row, first, last) {
  return ranges(row).length ? clip([row], first, last).length > 0 : row.day >= first && row.day <= last;
}
export function dates(first, last) {
  const count = Math.round((Date.parse(last) - Date.parse(first)) / 86400000) + 1;
  return Array.from({ length: Math.max(0, count) }, (_, index) => moveDay(first, index));
}
export const mean = (values) => values.length ? values.reduce((a, b) => a + b, 0) / values.length : null;
export const median = (values) => {
  const sorted = [...values].sort((a, b) => a - b);
  const pivot = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[pivot] : mean(sorted.slice(Math.max(0, pivot - 1), pivot + 1));
};
export const mins = (value) => value === null ? '' : Math.round(value / 6) / 10;
export const groups = (rows, key, first, last) => {
  const buckets = Map.groupBy(rows, row => row.context[key] || 'Unspecified');
  return [...buckets].map(([label, batch]) => [label, seconds(batch, first, last)]).sort((a, b) => b[1] - a[1]);
};

export function dayView(rows, day) {
  const first = boundary(day);
  const last = boundary(moveDay(day, 1));
  const parts = rows.flatMap(row => row.segments.filter(part => part.start < last && part.end > first)
    .map(part => ({ row, part, start: Math.max(first, part.start), end: Math.min(last, part.end) })));
  return { first, last, parts };
}

export function hourly(rows, first, last) {
  const bins = Array.from({ length: 7 }, () => Array.from({ length: 24 }, () => ({
    focus: 0, pause: 0, deep: 0, quality: new Map(),
  })));
  const qualityByPeriod = [new Map(), new Map()];
  for (const day of dates(first, last)) {
    const view = dayView(rows, day);
    if (!view.parts.length) continue;
    const weekday = (new Date(day).getUTCDay() + 1) % 7;
    for (let start = view.first; start < view.last; start += 3600) {
      const hour = Number(clockAt(start).slice(0, 2));
      const end = Math.min(start + 3600, view.last);
      const intervals = { focus: [], pause: [], deep: [] };
      const bin = bins[weekday][hour];
      for (const item of view.parts) {
        if (item.start >= end || item.end <= start) continue;
        const bounds = [Math.max(start, item.start), Math.min(end, item.end)];
        intervals[item.part.kind].push(bounds);
        if (item.part.kind === 'focus') {
          if (item.row.context.activity === 'Deep Work') intervals.deep.push(bounds);
          if (item.row.context.quality) {
            bin.quality.set(item.row.id, item.row.context.quality);
            qualityByPeriod[+(hour >= 12)].set(item.row.id, item.row.context.quality);
          }
        }
      }
      for (const kind of Object.keys(intervals)) bin[kind] += uniqueDuration(intervals[kind]);
    }
  }
  return { bins, qualityByPeriod };
}

export function summarize(rows, first, last) {
  const selected = rows.filter(row => inRange(row, first, last));
  const days = dates(first, last).map(day => {
    const records = selected.filter(row => inRange(row, day, day));
    return { day, count: records.length, time: records.length ? seconds(records, day, day) : null };
  });
  const recorded = days.filter(day => day.time !== null);
  const actual = seconds(selected, first, last);
  const lengths = selected.map(row => seconds([row], first, last));
  const starts = selected.flatMap(row => ranges(row).map(part => part.start)).filter(value => first <= dayAt(value) && dayAt(value) <= last);
  const direction = selected.filter(row => row.day >= first && row.day <= last);
  const planned = direction.filter(row => row.planned);
  const outcomes = Map.groupBy(selected.filter(row => row.context.outcome), row => row.context.outcome);
  const quality = selected.map(row => row.context.quality).filter(Boolean);
  const energy = selected.map(row => row.context.energy).filter(Boolean);
  return {
    selected, days, recorded, actual, planned: planned.reduce((sum, row) => sum + row.planned, 0),
    plannedActual: planned.reduce((sum, row) => sum + row.actual, 0), plannedCount: planned.length,
    comparisons: planned.map(row => ({ project: row.context.project || row.context.task || row.day, planned: row.planned, actual: row.actual })),
    meanDay: mean(recorded.map(day => day.time)), meanSession: mean(lengths), medianSession: median(lengths),
    longest: selected.length ? Math.max(0, ...clip(selected, first, last).map(([a,b]) => b - a)) : null,
    paused: uniqueDuration(clip(selected, first, last, 'pause')),
    quality: mean(quality), energy: mean(energy), qualityCount: quality.length,
    outcomeCount: [...outcomes.values()].flat().length, outcomes,
    study: seconds(selected.filter(row => row.context.area === 'Study'), first, last),
    work: seconds(selected.filter(row => row.context.area === 'Work' || row.context.area === 'Personal'), first, last),
    deep: seconds(selected.filter(row => row.context.activity === 'Deep Work'), first, last),
    projects: groups(selected.filter(row => row.context.area !== 'Study'), 'project', first, last),
    courses: groups(selected.filter(row => row.context.area === 'Study'), 'project', first, last),
    areas: groups(selected, 'area', first, last),
    timed: selected.filter(row => ranges(row).length).length, lengths,
    firstStart: starts.length ? Math.min(...starts) : null, lastStart: starts.length ? Math.max(...starts) : null,
  };
}

export function markdown(rows, first, last) {
  const summary = summarize(rows, first, last);
  const list = (items) => items.map(([name, value]) => name + ' (' + mins(value) + ' min)').join(', ') || '—';
  const low = boundary(first), high = boundary(moveDay(last, 1));
  const timeOfDay = [0, 0, 0, 0];
  const hours = hourly(summary.selected, first, last).bins;
  for (const weekday of hours) weekday.forEach((value, hour) => { timeOfDay[Math.floor(hour / 6)] += value.focus; });
  const when = (value) => value === null ? '—' : dayAt(value) + ' ' + clockAt(value);
  const deviations = summary.selected.filter(row => row.planned && row.context.note)
    .map(row => (row.context.project || row.day) + ' ' + mins(row.actual - row.planned) + ' min (' + row.context.note.replace(/\s+/g, ' ') + ')');
  const facts = [
    ['Date', first === last ? first : first + ' – ' + last],
    ['Timezone', tz],
    ['Study Actual (min)', summary.selected.length ? mins(summary.study) : '—'],
    ['Personal Work Actual (min)', summary.selected.length ? mins(summary.work) : '—'],
    ['Total Actual (min)', summary.selected.length ? mins(summary.actual) : '—'],
    ['Planned Focus (min)', summary.planned ? mins(summary.planned) : '—'],
    ['Deep Work Actual (min)', summary.selected.length ? mins(summary.deep) : '—'],
    ['Project Breakdown', list(summary.projects)], ['Course Breakdown', list(summary.courses)],
    ['Session Count', summary.selected.length], ['Average Session Duration (min)', mins(summary.meanSession) || '—'],
    ['Pause Duration (min)', summary.selected.length ? mins(summary.paused) : '—'], ['Average Focus Quality', summary.quality?.toFixed(2) ?? '—'],
    ['Plan Outcomes', [...summary.outcomes].map(([key, value]) => key + ' ' + value.length).join(', ') || '—'],
    ['Plan Deviation', deviations.join(' · ') || '—'],
    ['Data Coverage', summary.recorded.length + '/' + summary.days.length + ' days with records, ' + summary.timed + '/' + summary.selected.length + ' sessions with timestamps, ' + summary.qualityCount + ' quality ratings'],
    ['First / Last Focus Session', when(summary.firstStart) + ' / ' + when(summary.lastStart)],
    ['Time-of-day Breakdown', summary.timed ? timeOfDay.map((value, index) => String(index * 6).padStart(2, '0') + ':00 ' + mins(value) + ' min').join(' · ') : '—'],
    ['UTC Reporting Bounds', new Date(low * 1000).toISOString() + ' – ' + new Date(high * 1000).toISOString()],
  ];
  return '# Focus Tracker · Program Manager Report\n\n' + facts.map(([key, value]) => '- **' + key + '**: ' + value).join('\n') + '\n';
}

function csvCell(value) {
  const literal = typeof value === 'string' && /^[\s]*[=+\-@\t\r]/.test(value) ? "'" + value : String(value ?? '');
  return '"' + literal.replaceAll('"', '""') + '"';
}
export const csv = (rows) => '\uFEFF' + rows.map(row => row.map(csvCell).join(',')).join('\r\n') + '\r\n';

export function rawCsv(rows) {
  const header = ['id','date','timezone','mode','start_utc','end_utc','planned_seconds','actual_seconds','pause_seconds','interruptions',
    'area','project','task','activity','quality','energy','outcome','note','segments'];
  const timestamp = (value) => value === undefined ? '' : new Date(value * 1000).toISOString();
  return csv([header, ...rows.map(row => {
    const parts = ranges(row);
    return [row.id, row.day, tz, row.mode, timestamp(parts[0]?.start), timestamp(parts.at(-1)?.end), row.planned, row.actual,
      pause(row), ranges(row, 'pause').length, ...header.slice(10, 18).map(key => row.context[key]), JSON.stringify(row.segments)];
  })]);
}

export function summaryCsv(rows, first, last, weekly) {
  const periods = [];
  for (let cursor = first; cursor <= last;) {
    const end = weekly ? moveDay(cursor, (5 - new Date(cursor).getUTCDay() + 7) % 7) : cursor;
    periods.push([cursor, end > last ? last : end]);
    cursor = moveDay(end, 1);
  }
  return csv([['from','to','timezone','actual_min','study_min','personal_work_min','planned_min','deep_work_min','sessions','pause_min','mean_quality','days_with_data'],
    ...periods.map(([start, end]) => {
      const report = summarize(rows, start, end);
      return [start, end, tz, report.selected.length ? mins(report.actual) : '', report.selected.length ? mins(report.study) : '',
        report.selected.length ? mins(report.work) : '', report.planned ? mins(report.planned) : '', report.selected.length ? mins(report.deep) : '',
        report.selected.length, report.selected.length ? mins(report.paused) : '', report.quality ?? '', report.recorded.length];
    })]);
}
