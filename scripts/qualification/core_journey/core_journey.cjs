// The browser half of run.py. Sample children only. A check is recorded once,
// on its first attempt; a failed check stops the journey, and everything after
// it is reported NOT RUN.
const fs = require('fs'), path = require('path');
const pw = require('playwright');
const F = JSON.parse(fs.readFileSync(process.env.FIX)), PASSWORD = process.env.PARENT_PASSWORD;
const EXPECTED = ['parent signs in', 'three children are entered', 'save sends everything entered', 'save is accepted',
  'the server holds everything saved', 'setup shows the same after navigation', 'setup shows the same after a restart',
  'the server holds everything after a restart', 'child signs in and Bede opens the lesson', 'Bede answers the child',
  'a reload keeps the child in the lesson', 'the child comes back after a restart and Bede resumes', 'Bede answers after resuming'];
fs.writeFileSync(path.join(F.out, 'expected.json'), JSON.stringify(EXPECTED));
const checks = [];
function record(name, ok, detail = '') {
  if (!EXPECTED.includes(name)) throw new Error('undeclared check ' + name);
  checks.push({ name, ok, detail }); fs.writeFileSync(path.join(F.out, 'checks.json'), JSON.stringify(checks));
}
async function check(name, fn) {
  const t0 = Date.now();
  try { const v = await fn(); record(name, true); console.log('ok', name, Date.now() - t0 + 'ms'); return v; }
  catch (e) { record(name, false, String(e.message || e).slice(0, 1500)); throw e; }
}
// Every difference between two plain values, as readable paths.
function diff(a, b, at = '') {
  if (JSON.stringify(a) === JSON.stringify(b)) return [];
  if (a && b && typeof a === 'object' && typeof b === 'object')
    return [...new Set([...Object.keys(a), ...Object.keys(b)])].flatMap(k => diff(a[k], b[k], `${at}/${k}`));
  return [`${at}: ${JSON.stringify(a)} became ${JSON.stringify(b)}`];
}
const same = (a, b, what) => { const d = diff(a, b); if (d.length) throw new Error(`${what}: ${d.join('; ')}`); };

const CHILDREN = [
  { student_name: 'Sample Learner A', preferred_name: 'Sam', name_pronunciation: 'SAM', grade: '1', pin: '582916', reply_depth: 'quicker',
    mode: /^📖|Book Companion/, companion_mode: 'book_companion', add: ['Nature Study'], drop: [], current_unit: 'Farm animals',
    faith_emphasis: 'Patience', learning_support: ['Shorter passages at a time'], letter_spacing: 'wide', line_spacing: 'relaxed',
    sprint_minutes: 20, frequent_break_offers: true, save_lesson_conversations: false, appearance_locked: true,
    lesson_focus: 'Count to twenty', resume: null },
  { student_name: 'Sample Learner B', preferred_name: 'Bee', name_pronunciation: 'BEE', grade: '4', pin: '694217', reply_depth: 'deeper',
    mode: /A Bit More Structure/, companion_mode: 'guided', add: ['Latin & Christian Foundations', 'Logic'], drop: ['Language Arts'],
    current_unit: 'Ancient Egypt', faith_emphasis: 'Courage', learning_support: ['More time to answer', 'One step at a time'],
    letter_spacing: 'wider', line_spacing: 'loose', sprint_minutes: 30, frequent_break_offers: false, save_lesson_conversations: true,
    appearance_locked: false, lesson_focus: 'Fractions with pictures',
    resume: { label: 'Mathematics', subject: 'mathematics', stopped_at: 'Halves and quarters of a loaf', next_step: 'Compare two thirds and three quarters', sticking_point: 'Bigger numbers below' } },
  { student_name: 'Sample Learner C', preferred_name: '', name_pronunciation: '', grade: '7', pin: '815372', reply_depth: 'auto',
    mode: /Full Daily Plan/, companion_mode: 'full_plan', add: ['Greek & New Testament Foundations'], drop: ['Science', 'Nature Study'],
    current_unit: 'The Roman Republic', faith_emphasis: '', learning_support: [], letter_spacing: 'normal', line_spacing: 'normal',
    sprint_minutes: 60, frequent_break_offers: false, save_lesson_conversations: false, appearance_locked: false,
    lesson_focus: '', resume: null },
];

// Everything a card shows: every field's value and every on/off button, in
// order. Compared before the save, after navigation and after a restart.
const screen = p => p.evaluate(() => [...document.querySelectorAll('input[placeholder="e.g. Emma"]')].map(name => {
  let card = name; while (!card.querySelector('textarea, select[aria-label="Grade"]') || !/Session context/.test(card.textContent)) card = card.parentElement;
  return [...card.querySelectorAll('input, select, textarea, button[aria-pressed], button[aria-checked]')]
    .filter(el => el.type !== 'password' && !/pin/i.test((el.placeholder || '') + el.id + (el.getAttribute('autocomplete') || '')))
    .map(el => el.tagName === 'BUTTON' ? `${el.textContent.trim()}=${el.getAttribute('aria-pressed') ?? el.getAttribute('aria-checked')}`
      : `${el.id.replace(/-\d+$/, '') || el.placeholder || el.closest('label, div')?.textContent.trim().slice(0, 40)}=${el.type === 'checkbox' ? el.checked : el.value}`);
}));
const cardOf = (p, i) => p.locator('input[placeholder="e.g. Emma"]').nth(i).locator('xpath=ancestor::div[contains(@class,"p-5")][1]');
const after = (card, label) => card.locator('label', { hasText: label }).first().locator('xpath=following-sibling::*[self::input or self::select or self::textarea][1]');
const toggleBeside = (card, text) => card.getByText(text, { exact: true }).locator('xpath=ancestor::div[2]').getByRole('button');

async function enter(p, i, c) {
  const card = cardOf(p, i);
  await card.getByPlaceholder('e.g. Emma').fill(c.student_name);
  await card.locator(`#preferred-name-${i}`).fill(c.preferred_name);
  await card.locator(`#name-pronunciation-${i}`).fill(c.name_pronunciation);
  await card.locator(`#reply-depth-${i}`).selectOption(c.reply_depth);
  await card.getByLabel('Grade', { exact: true }).selectOption(c.grade);
  await card.getByRole('button', { name: c.mode }).click();
  // One click, then the page's own answer that it took, then the next.
  for (const [names, want] of [[c.add, 'true'], [c.drop, 'false']]) for (const name of names) {
    const b = card.getByRole('button', { name: new RegExp('^' + name.replace(/[&]/g, '\\&')) }).and(card.locator('button[aria-pressed]'));
    if (await b.getAttribute('aria-pressed') === want) throw new Error(`${name} was already ${want}; the sample plan is wrong`);
    await b.click(); await b.and(p.locator(`[aria-pressed="${want}"]`)).waitFor({ timeout: 5000 });
  }
  await toggleBeside(card, 'Voice verification').click(); await card.getByText('PIN-only', { exact: false }).waitFor();
  if (c.appearance_locked) await toggleBeside(card, 'Lock chat appearance').click();
  if (c.resume) {
    await card.getByRole('button', { name: 'Add a lesson to resume' }).click();
    await card.locator('select').filter({ has: p.locator('option', { hasText: 'Choose a subject' }) }).selectOption({ label: c.resume.label });
    await after(card, 'Where we stopped').fill(c.resume.stopped_at);
    await after(card, 'Take it up here').fill(c.resume.next_step); await after(card, 'What was hard').fill(c.resume.sticking_point);
  }
  await card.getByRole('button', { name: 'Session context (optional)' }).click();
  await after(card, 'Current Unit of Study').fill(c.current_unit); await after(card, 'Faith / Virtue Focus').fill(c.faith_emphasis);
  await after(card, 'What helps this child').fill(c.learning_support.join(', '));
  await card.getByLabel('Space between letters').selectOption(c.letter_spacing); await card.getByLabel('Space between lines').selectOption(c.line_spacing);
  await card.getByLabel('Learning sprint length').selectOption(String(c.sprint_minutes));
  await card.getByLabel('Offer a break every 20 minutes').setChecked(c.frequent_break_offers);
  await card.getByTestId('save-lesson-conversations').setChecked(c.save_lesson_conversations);
  await after(card, 'Note for Bede').fill(c.lesson_focus);
}
const entered = c => ({ student_name: c.student_name, preferred_name: c.preferred_name || null, name_pronunciation: c.name_pronunciation || null,
  grade: c.grade, reply_depth: c.reply_depth, companion_mode: c.companion_mode, current_unit: c.current_unit, faith_emphasis: c.faith_emphasis || null,
  learning_support: c.learning_support, letter_spacing: c.letter_spacing, line_spacing: c.line_spacing, sprint_minutes: c.sprint_minutes,
  frequent_break_offers: c.frequent_break_offers, save_lesson_conversations: c.save_lesson_conversations, appearance_locked: c.appearance_locked,
  voice_required: false, lesson_focus: c.lesson_focus || null, has: c.add.length, lacks: 0,
  resume: c.resume ? [c.resume.subject, c.resume.stopped_at, c.resume.next_step, c.resume.sticking_point] : null });
const ID = { 'Nature Study': 'nature_study', 'Latin & Christian Foundations': 'latin', Logic: 'logic', 'Language Arts': 'language_arts',
  'Greek & New Testament Foundations': 'greek', Science: 'science' };
// The server keeps an optional line left blank as '' and the form sends none:
// both mean "nothing entered".
const stored = (c, s) => ({ ...Object.fromEntries(Object.keys(entered(c)).map(k => [k, s[k] === '' ? null : s[k] ?? null])),
  has: c.add.filter(n => s.subjects.includes(ID[n])).length, lacks: c.drop.filter(n => s.subjects.includes(ID[n])).length,
  resume: s.lesson_resume?.length ? [s.lesson_resume[0].subject, s.lesson_resume[0].stopped_at, s.lesson_resume[0].next_step, s.lesson_resume[0].sticking_point] : null });

const api = (p, url, method = 'GET', body) => p.evaluate(async ([url, method, body]) => {
  const key = Object.keys(sessionStorage).find(k => { try { return JSON.parse(sessionStorage.getItem(k))?.state?.token; } catch { return false; } });
  const r = await fetch('/api' + url, { method, headers: { Authorization: 'Bearer ' + JSON.parse(sessionStorage.getItem(key)).state.token, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) });
  const text = await r.text(); if (!r.ok) throw new Error(`${method} ${url} -> ${r.status} ${text.slice(0, 200)}`); return text && JSON.parse(text);
}, [url, method, body]);
const plans = async p => Object.fromEntries((await api(p, '/pod/configs')).map(({ config_version, ...c }) => [c.student_name, c]));
async function restart() {
  const done = path.join(F.ctl, 'restarted'); fs.rmSync(done, { force: true });
  await new Promise((resolve, reject) => {
    const w = fs.watch(F.ctl, () => { if (fs.existsSync(done)) { clearTimeout(t); w.close(); resolve(); } });
    const t = setTimeout(() => { w.close(); reject(new Error('Bede did not come back after its restart')); }, 240000);
    fs.writeFileSync(path.join(F.ctl, 'restart'), '');
  });
}
async function parentSignIn(p) {
  await p.goto(F.ui + '/'); await p.getByPlaceholder(/password/i).fill(PASSWORD);
  await p.getByRole('button', { name: /Enter as Parent/ }).click(); await p.waitForURL(/setup|pod/);
}
// Setup is ready when it shows the saved children, not when a timer ends.
async function openSetup(p, children) {
  await p.goto(F.ui + '/setup');
  await p.waitForFunction(names => JSON.stringify([...document.querySelectorAll('input[placeholder="e.g. Emma"]')].map(i => i.value)) === names,
    JSON.stringify(children.map(c => c.student_name)));
  // Setup opens this section itself when it holds notes; a click would shut it.
  for (let i = 0; i < children.length; i++) {
    const card = cardOf(p, i);
    if (!await after(card, 'Note for Bede').count()) await card.getByRole('button', { name: 'Session context (optional)' }).click();
    await after(card, 'Note for Bede').waitFor();
  }
}
// A reply is done when the server says so and the page shows it with the
// answer box ready. Words are never judged here.
async function reply(c, act) {
  const n = await c.evaluate(() => window.__turns?.length ?? 0).catch(() => 0);
  await act();
  await c.waitForFunction(n => window.__turns?.length > n && window.__turns[n].body !== undefined, n, { timeout: F.reply_ms });
  const turn = await c.evaluate(n => window.__turns[n], n);
  if (turn.status !== 200) throw new Error(`/tutor/chat -> ${turn.status} ${turn.body.slice(0, 200)}`);
  const events = turn.body.split(/\r?\n/).filter(l => l.startsWith('data:')).map(l => { try { return JSON.parse(l.slice(5)); } catch { return {}; } });
  const text = events.filter(e => e.type === 'text').map(e => e.content).join('');
  if (!events.some(e => e.type === 'done')) throw new Error('the reply never finished');
  if (!text.trim()) throw new Error('the reply had no words');
  if (/let a grown-up know|try again/i.test(text) && text.length < 300) throw new Error('Bede gave its "not working" line: ' + text);
  const first = text.replace(/[*_#`]/g, '').trim().split(/\s+/).slice(0, 4).join(' ');
  await c.waitForFunction(words => document.body.innerText.replace(/\s+/g, ' ').includes(words) &&
    (t => t && !t.disabled)([...document.querySelectorAll('textarea')].pop()), first, { timeout: 30000 });
  return { text, sent: JSON.parse(turn.sent) };
}
// The browser does not keep a streamed reply for the script to read, so the
// page keeps its own copy of each one. The app reads the original, unchanged.
async function childPage(b) {
  const c = await (await b.newContext({ viewport: { width: 820, height: 1180 } })).newPage();
  await c.addInitScript(() => {
    window.__turns = []; const real = window.fetch;
    window.fetch = async (...a) => {
      const url = String(a[0]?.url ?? a[0]); if (!url.includes('/tutor/chat')) return real(...a);
      const turn = { sent: a[1]?.body }; window.__turns.push(turn);
      const r = await real(...a); turn.status = r.status;
      r.clone().text().then(t => { turn.body = t; }, e => { turn.body = 'cut off: ' + e; });
      return r;
    };
  });
  return c;
}
async function childSignIn(c, kid) {
  await c.goto(F.ui + '/?returnTo=' + encodeURIComponent('/session?student=' + kid.student_name));
  // This child's own tablet link names them, so sign-in greets them and asks
  // for the PIN alone.
  await c.getByRole('button', { name: /Student/ }).first().click(); await c.getByText(kid.student_name).first().waitFor();
  await c.getByPlaceholder('Enter PIN').fill(kid.pin);
  return reply(c, async () => {
    await c.getByRole('button', { name: /Continue/ }).click();
    const intro = c.getByRole('button', { name: "Let's begin!" }), box = c.locator('textarea').last();
    await intro.or(box).first().waitFor(); if (await intro.isVisible()) await intro.click();
  });
}
const answer = (c, words) => reply(c, async () => { const t = c.locator('textarea').last(); await t.fill(words); await t.press('Enter'); });

(async () => {
  const b = await (F.browser === 'webkit' ? pw.webkit.launch() : pw.chromium.launch(F.browser === 'chromium' ? {} : { channel: F.browser }));
  let p;
  try {
    p = await (await b.newContext({ viewport: { width: 1366, height: 900 } })).newPage(); p.on('dialog', d => d.accept());
    await check('parent signs in', () => parentSignIn(p));
    const before = await check('three children are entered', async () => {
      await p.goto(F.ui + '/setup'); await p.waitForResponse(r => r.url().endsWith('/api/pod/configs') && r.request().method() === 'GET');
      for (let i = 0; i < CHILDREN.length; i++) {
        if (i) { await p.getByRole('button', { name: 'Add Another Student' }).click(); await cardOf(p, i).waitFor(); }
        await enter(p, i, CHILDREN[i]);
      }
      return screen(p);
    });
    await p.getByRole('checkbox', { name: /I understand that Bede is an AI assistant/ }).check();
    await p.getByRole('checkbox', { name: /I am the parent or legal guardian/ }).check();
    const [saved] = await Promise.all([
      p.waitForResponse(r => r.url().endsWith('/api/pod/configs') && r.request().method() === 'POST'),
      p.getByRole('button', { name: 'Open Pod Dashboard — 3 Students' }).click()]);
    await check('save sends everything entered', async () => {
      const sent = saved.request().postDataJSON().configs; if (sent.length !== 3) throw new Error(`${sent.length} children sent`);
      CHILDREN.forEach((c, i) => same(entered(c), stored(c, sent[i]), c.student_name));
    });
    await check('save is accepted', async () => { if (!saved.ok()) throw new Error(`POST /pod/configs -> ${saved.status()} ${await saved.text()}`); await p.waitForURL(/\/pod/); });
    const held = await check('the server holds everything saved', async () => {
      const now = await plans(p); CHILDREN.forEach(c => { if (!now[c.student_name]) throw new Error(c.student_name + ' is missing'); same(entered(c), stored(c, now[c.student_name]), c.student_name); }); return now;
    });
    await check('setup shows the same after navigation', async () => { await openSetup(p, CHILDREN); same(before, await screen(p), 'Setup'); });
    await api(p, '/auth/elevate', 'POST', { password: PASSWORD });
    for (const c of CHILDREN) await api(p, `/pod/child-pins/${encodeURIComponent(c.student_name)}`, 'PUT', { pin: c.pin });
    await restart();
    await check('setup shows the same after a restart', async () => { await parentSignIn(p); await openSetup(p, CHILDREN); same(before, await screen(p), 'Setup'); });
    await check('the server holds everything after a restart', async () => same(held, await plans(p), 'plans'));

    const kid = CHILDREN[1]; let c = await childPage(b); p = c;
    await check('child signs in and Bede opens the lesson', () => childSignIn(c, kid));
    await check('Bede answers the child', () => answer(c, 'I think half a loaf is bigger than a quarter of a loaf.'));
    await check('a reload keeps the child in the lesson', async () => {
      await c.reload(); const t = c.locator('textarea').last(); await t.waitFor();
      if (!new URL(c.url()).pathname.startsWith('/session')) throw new Error('back at ' + c.url());
      await c.waitForFunction(() => { const t = [...document.querySelectorAll('textarea')].pop(); return t && !t.disabled; }, null, { timeout: F.reply_ms });
    });
    await c.context().close(); await restart();
    c = await childPage(b); p = c;
    await check('the child comes back after a restart and Bede resumes', async () => {
      const { sent } = await childSignIn(c, kid);
      const r = sent.session_config.lesson_resume[0]; same([kid.resume.subject, kid.resume.stopped_at], [r.subject, r.stopped_at], 'the resume note sent with the lesson');
    });
    await check('Bede answers after resuming', () => answer(c, 'We were sharing a loaf into quarters.'));
  } catch (e) {
    console.log('STOPPED', String(e.stack || e).slice(0, 2500)); process.exitCode = 1;
    await p?.screenshot({ path: path.join(F.out, 'stopped.png'), fullPage: true }).catch(() => {});
  } finally { await b.close(); }
})();
