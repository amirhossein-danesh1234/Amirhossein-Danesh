import assert from 'node:assert/strict';
import { spawn } from 'node:child_process';
import { once } from 'node:events';
import { createRequire } from 'node:module';
import { join } from 'node:path';

const require = createRequire(import.meta.url);
const { chromium } = require(process.env.FOCUS_PLAYWRIGHT || 'playwright');
const fixture = [
  'from tempfile import TemporaryDirectory',
  'from pathlib import Path',
  'from datetime import datetime, timedelta',
  'from core import Store, TEHRAN',
  'from local_web import start_local',
  'with TemporaryDirectory() as test:',
  '    store = Store(Path(test) / "focus.sqlite")',
  '    yesterday = (datetime.now(TEHRAN) - timedelta(days=1)).date().isoformat()',
  '    store.manual(yesterday, "", "09:00", "09:40", {"project": "برنامهٔ تست", "area": "Study", "quality": 4})',
  '    server = start_local(store, "fixture", Path("public/focus").resolve())',
  '    print(server.server_port, flush=True)',
  '    input()',
  '    server.shutdown()',
  '    server.server_close()',
].join('\n');

const proc = spawn('python', ['-u', '-c', fixture], { env: { ...process.env, PYTHONPATH: 'focus-tracker' } });
proc.stderr.pipe(process.stderr);
const closed = once(proc, 'close');
let browser;
try {
  const [buffer] = await once(proc.stdout, 'data');
  const port = Number(String(buffer).trim());
  assert(port);
  browser = await chromium.launch({ channel: 'chrome', headless: true });
  const page = await browser.newPage({ viewport: { width: 1240, height: 900 }, acceptDownloads: true });
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  const origin = 'http://127.0.0.1:' + port;
  assert.equal((await page.request.get(origin + '/focus/api/performance')).status(), 401);
  await page.goto(origin + '/focus/center.html#key=fixture');
  await page.locator('#metrics .metric').first().waitFor();
  await page.locator('.track button.personal').waitFor();
  await page.locator('.track button.personal').click();
  assert.ok(await page.locator('#editor').isVisible());
  await page.locator('#close').click();
  if (process.env.FOCUS_SMOKE_CAPTURES) await page.screenshot({ path: join(process.env.FOCUS_SMOKE_CAPTURES, 'focus-center.png') });

  const dialog = page.locator('#editor');
  const form = (kind) => page.locator('[data-form=' + kind + ']');
  async function submit() {
    await dialog.locator('button.primary').click();
    await dialog.waitFor({ state: 'hidden', timeout: 5000 }).catch(async () => {
      throw new Error('Editor error: ' + await page.locator('#editor-error').textContent());
    });
  }
  await page.locator('[data-view=log]').click();
  await form('daily').click();
  await dialog.locator('[name="field:mood"]').selectOption('4');
  await dialog.locator('[name="field:notes"]').fill('یادداشت خصوصی تست');
  await submit();
  await page.waitForFunction(() => document.querySelectorAll('#observations .record').length === 1);
  await form('event_category').click();
  await dialog.locator('[name=name]').fill('دستهٔ تست');
  const categoryReload = page.waitForResponse(response => response.url().endsWith('/api/performance') && response.request().method() === 'GET');
  await submit();
  await categoryReload;
  await form('event').click();
  await dialog.locator('[name=category_id]').selectOption({ label: 'دستهٔ تست' });
  await dialog.locator('[name="field:intensity"]').selectOption('2');
  await submit();
  await page.waitForFunction(() => document.querySelectorAll('#observations .record').length === 2);
  await page.locator('[data-view=work]').click();
  for (const [kind, name, parent] of [
    ['project', 'پروژهٔ تست', null], ['phase', 'فاز تست', 'پروژهٔ تست'],
    ['work_package', 'بستهٔ تست', 'پروژهٔ تست › فاز تست'], ['task', 'وظیفهٔ تست', 'پروژهٔ تست › فاز تست › بستهٔ تست'],
  ]) {
    await form('work').click();
    await dialog.locator('[name=kind]').selectOption(kind);
    await dialog.locator('[name=name]').fill(name);
    if (parent) await dialog.locator('[name=parent_id]').selectOption({ label: parent });
    await submit();
    await page.locator('#work-items .record strong', { hasText: name }).first().waitFor();
  }
  await page.locator('[data-view=agents]').click();
  await form('agent').click();
  await dialog.locator('[name="field:project_task"]').fill('اجرای تست');
  await dialog.locator('[name="field:acceptance_status"]').selectOption('first_pass');
  await submit();
  await page.locator('#agent-runs .record').first().waitFor();
  await page.locator('[data-view=exports]').click();
  await page.locator('#export-format').selectOption('json');
  const downloadWait = page.waitForEvent('download');
  await page.locator('#download').click();
  const file = await downloadWait;
  assert.match(file.suggestedFilename(), /\.json$/);
  const bytes = await file.createReadStream();
  let exported = '';
  for await (const chunk of bytes) exported += chunk;
  const content = JSON.parse(exported);
  assert.equal(content.focus_sessions.length, 1);
  assert.equal(content.daily_checkins.length, 0);
  assert.equal(content.context_events.length, 0);
  assert.equal(content.agent_runs.length, 1);
  assert.doesNotMatch(exported, /یادداشت خصوصی تست/);
  await page.setViewportSize({ width: 390, height: 800 });
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  assert.deepEqual(errors, []);
  console.log('Chrome passed private API, Timeline, optional check-in, custom events, four-level hierarchy, manual agent entry, safe JSON download and mobile layout.');
} finally {
  if (browser) await browser.close();
  proc.stdin.end('\n');
  await closed;
}
