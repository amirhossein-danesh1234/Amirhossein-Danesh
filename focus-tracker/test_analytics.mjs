import assert from 'node:assert/strict';
import { writeFileSync } from 'node:fs';
import { boundary, clockAt, dayView, hourly, markdown, rawCsv, seconds, summarize, summaryCsv } from '../public/focus/analytics.js';

const first = '2025-11-03', last = '2025-11-04', midnight = boundary(last);
const focus = (start, end) => ({ kind: 'focus', start, end });
const records = [
  { id: 'one', day: first, mode: 'timer', actual: 1800, planned: 1500,
    context: { project: 'Quantum Mechanics I', area: 'Study', activity: 'Deep Work', quality: 4, energy: 3, outcome: 'Completed' },
    segments: [focus(midnight - 600, midnight + 300), {kind: 'pause', start: midnight + 300, end: midnight + 600},
      focus(midnight + 600, midnight + 1500)] },
  { id: 'two', day: last, mode: 'manual', actual: 1200, planned: null,
    context: { project: 'Focus Tracker', area: 'Work', note: '=SUM(A1)' }, segments: [] },
  { id: 'three', day: last, mode: 'stopwatch', actual: 150, planned: null,
    context: { project: 'Focus Tracker', area: 'Work', quality: 2 }, segments: [focus(midnight, midnight + 150)] },
];
const report = summarize(records, first, last);
assert.equal(clockAt(midnight), '00:00');
assert.equal(seconds(records, first, first), 600);
assert.equal(seconds(records, last, last), 2400);
assert.equal(report.actual, 3000);
assert.equal(report.meanDay, 1500);
assert.equal(report.quality, 3);
assert.equal(report.paused, 300);
assert.equal(report.study, 1800);
assert.equal(report.plannedActual, 1800);
assert.equal(dayView(records, last).parts.length, 4);
const { bins } = hourly(records, first, last);
assert.equal(bins.flat().reduce((sum, bin) => sum + bin.focus, 0), 1800);
assert.equal(bins[3][0].focus, 1200);
assert.equal(bins[3][0].pause, 300);
assert.match(rawCsv(records), /"'\u003dSUM\(A1\)"/);
assert.match(summaryCsv(records, first, last, false), /"2025-11-04","2025-11-04","Asia\/Tehran","40"/);
assert.match(summaryCsv(records, first, last, true), /"2025-11-03","2025-11-04","Asia\/Tehran","50"/);
const sample = markdown(records, first, last);
assert.match(sample, /Total Actual \(min\)\*\*: 50/);
assert.match(sample, /2\/3 sessions with timestamps/);
assert.deepEqual(JSON.parse(JSON.stringify({ timezone: 'Asia/Tehran', sessions: records })).sessions, records);
if (process.argv[2]) writeFileSync(process.argv[2], sample);
console.log('Focus Tracker analytics, timeline, heatmap and exports passed.');
