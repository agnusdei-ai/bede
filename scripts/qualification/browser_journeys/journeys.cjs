// Cross-platform browser journeys (#599/#755). Sample data only.
// Started by run_journeys.py. Every browser in F.browsers runs at once
// against ONE service: per browser, one parent device and one child device.
// Browsers are the real installed ones on the runner: Google Chrome
// (channel "chrome"), Microsoft Edge (channel "msedge"), and on macOS
// Playwright's WebKit build (the Safari engine, NOT Safari itself), and
// Playwright's Firefox build (the Gecko engine, NOT branded Firefox).
//
// F.profile 'mobile' instead runs a smaller set of journeys in Playwright
// DEVICE EMULATION (viewport, user agent, touch). Emulation is not a phone:
// results are labelled 'emulated' and never stand in for a physical device
// (see docs/release/DEVICE_QUALIFICATION.md).
const pw = require('playwright');
const fs = require('fs');
const path = require('path');
const F = JSON.parse(fs.readFileSync(process.env.FIX));
// The parent password travels in the environment, never in fixture.json,
// because fixture.json is uploaded as a workflow artifact. Read it once, here,
// and stop at once if it is missing: typing `undefined` into the sign-in form
// fails every parent check with a message that names no cause.
const PARENT_PASSWORD = process.env.JOURNEY_PARENT_PASSWORD;
if (!PARENT_PASSWORD) { console.error('JOURNEY_PARENT_PASSWORD is not set'); process.exit(2); }
const OUT = F.out, CTL = F.ctl, T0 = Date.now(), now = () => Date.now();
const steps = [], checks = [];
const PROFILE = F.profile || 'desktop';
const N = PROFILE === 'mobile' ? F.devices.length : F.browsers.length, LEARNERS = Object.keys(F.learners);

function check(user, name, ok, note = '') { checks.push({ user, check: name, ok: !!ok, note: String(note).slice(0, 300) }); console.log(`${ok ? 'PASS' : 'FAIL'} ${user} ${name} ${String(note).slice(0, ok ? 200 : 2000)}`); }
// Ask Bede for a note on the draft, once. The draft goes through the lesson's
// safety check first. In a normal journey the model stub answers that check
// well inside its 3-second limit (STUB_MODERATION_DELAY_S), so a refusal here
// is a failure, never something to ask past: the "ask once more" this helper
// used to do hid exactly the fixture defect it was working around (#1019,
// job 146108016774). Refusals are tested on purpose, deliberately, by
// essayCheckFailures below.
async function askForEssayNote(studio, ask) {
  // An earlier note can still be showing, so wait for this ask's own answer.
  // Asking also saves first, so by then the server has the child's words.
  const answered = studio.page().waitForResponse((r) => r.request().method() === 'POST' && r.url().endsWith('/coach'), { timeout: 60000 });
  answered.catch(() => {});  // a failed click reports its own reason
  await ask.click();
  await answered;
  await ask.waitFor({ timeout: 60000 });  // the button reads differently until the answer is shown
  const coaching = studio.getByTestId('essay-coaching');
  const notice = studio.getByText("Bede can't read essays right now", { exact: false });
  await Promise.race([coaching.waitFor({ timeout: 60000 }), notice.waitFor({ timeout: 60000 })]
    .map((w) => w.catch(() => {})));
  if (!(await coaching.isVisible())) {
    throw new Error(await notice.isVisible() ? 'the safety check refused a normal note' : 'no note and no notice');
  }
}

// Plan a controlled moderation failure for drafts containing `marker`
// (model_stub.py's MODERATION_PLAN); keyed by text, so other journeys running
// at the same time are untouched.
function planModerationFailure(marker, mode, remaining) {
  const f = path.join(CTL, 'moderation-plan.json');
  let plan = {}; try { plan = JSON.parse(fs.readFileSync(f, 'utf8')); } catch { /* none yet */ }
  plan[marker] = { mode, remaining }; fs.writeFileSync(f, JSON.stringify(plan));
}
const stubEntries = () => { try { return fs.readFileSync(path.join(OUT, 'stub.jsonl'), 'utf8').split('\n').filter(Boolean).map((l) => JSON.parse(l)); } catch { return []; } };

// The safety check failing on purpose, as the child sees it. A persistent
// failure must release nothing however often the child asks; a deliberate
// retry after one failure must be checked again, not let through, and the
// first failure must stay on the record (the stub's log here; the API's own
// MODERATION_UNAVAILABLE audit is tests/test_safety_gate_routes.py's).
async function essayCheckFailures(who, studio, box, ask, base) {
  const coaching = studio.getByTestId('essay-coaching');
  const notice = studio.getByText("Bede can't read essays right now", { exact: false });
  // On a phone the essay and Bede's note are separate panels, so each action
  // first brings its own panel into view.
  const showEssay = async () => {
    if (await box.isVisible()) return;
    const mine = studio.getByRole('button', { name: 'My essay' });
    await ((await mine.count()) ? mine : studio.getByRole('button', { name: 'Write it' })).click();
  };
  const showNote = async () => { if (!(await ask.isVisible())) await studio.getByRole('button', { name: "Bede's note" }).click(); };
  const askAndSee = async () => {
    await showNote();
    await ask.click();
    await Promise.race([coaching.waitFor({ timeout: 60000 }), notice.waitFor({ timeout: 60000 })].map((w) => w.catch(() => {})));
    return { coached: await coaching.isVisible(), refused: await notice.isVisible() };
  };
  const saveText = async (t) => {
    await showEssay();
    await box.fill(t);
    await studio.getByTestId('essay-save-status').filter({ hasText: 'Saved' }).waitFor({ timeout: 30000 });
  };
  const coachingCalls = () => stubEntries().filter((e) => e.kind === 'essay-coaching').length;

  // 1. Persistent failure: an error every time; two deliberate asks.
  const PERSIST = 'The rooster crowed twice.';
  planModerationFailure(PERSIST, 'error', 99);
  await saveText(base + ' ' + PERSIST);
  const coachedBefore = coachingCalls();
  const p1 = await askAndSee(); const p2 = await askAndSee();
  const persistLog = stubEntries().filter((e) => e.plan_key === PERSIST);
  check(who, 'essay_persistent_check_failure_releases_nothing',
    !p1.coached && !p2.coached && p1.refused && p2.refused && coachingCalls() === coachedBefore
      && persistLog.length >= 2 && persistLog.every((e) => e.kind.startsWith('moderation-error')),
    `asks=${JSON.stringify([p1, p2])} planned_failures=${persistLog.length} coaching_calls_added=${coachingCalls() - coachedBefore}`);
  planModerationFailure(PERSIST, 'error', 0);

  // 2. Deliberate retry: the first check times out, the child asks again on
  // purpose, and the second ask is checked again before any note is written.
  const RETRY = 'The hen laid one brown egg.';
  planModerationFailure(RETRY, 'timeout', 1);
  await saveText(base + ' ' + RETRY);
  const r1 = await askAndSee();
  const r2 = await askAndSee();
  // Every check of this draft, in order: the planned timeout stays on the
  // record, then a real check (kind "moderation") before the note was written.
  const kinds = stubEntries().filter((e) => e.plan_key === RETRY).map((e) => e.kind.replace(/-cancelled$/, ''));
  check(who, 'essay_deliberate_retry_is_checked_again',
    !r1.coached && r1.refused && r2.coached && JSON.stringify(kinds) === JSON.stringify(['moderation-timeout', 'moderation']),
    `first=${JSON.stringify(r1)} second=${JSON.stringify(r2)} checks=${JSON.stringify(kinds)}`);
}

async function step(user, name, fn) {
  const t0 = now(); let ok = true, note = '', v;
  try { v = await fn(); } catch (e) {
    ok = false; note = String(e).split('\n')[0].slice(0, 240);
    // Playwright's call log says why a click or page load never finished.
    console.log(`ERRLOG ${user} ${name}: ${String(e.message || e).slice(0, 2000)}`);
  }
  steps.push({ user, step: name, t0: t0 - T0, ms: now() - t0, ok, note });
  console.log(`${ok ? 'ok  ' : 'ERR '} ${user} ${name} ${now() - t0}ms ${note}`);
  if (!ok) throw new Error(`${user}/${name}: ${note}`);
  return v;
}
const B = {};
const SIZE = { start: 2 * N, overlap: 2 * N, save: N, answer_done: N, reopen: 2 * N };
function get(n) { if (!B[n]) { let r; const p = new Promise(x => r = x); B[n] = { c: 0, p, r }; } return B[n]; }
function barrier(n) { const b = get(n); b.c++; if (b.c >= SIZE[n]) b.r(); return b.p; }
const waitFor = n => get(n).p;
function release(names) { for (const n of names) if (get(n).c < SIZE[n]) barrier(n); }
const waitFile = async (f, ms = 180000) => { for (let i = 0; i < ms / 200; i++) { if (fs.existsSync(path.join(CTL, f))) return; await new Promise(r => setTimeout(r, 200)); } throw new Error('timed out waiting for ' + f); };

const apiCall = (pg, p, method = 'GET', body) => pg.evaluate(async ([p, method, body]) => {
  let tok = null; for (const k of Object.keys(sessionStorage)) { try { const v = JSON.parse(sessionStorage.getItem(k)); if (v?.state?.token) tok = v.state.token } catch {} }
  const r = await fetch('/api' + p, { method, headers: { Authorization: 'Bearer ' + tok, 'Content-Type': 'application/json' }, body: body ? JSON.stringify(body) : undefined });
  return { status: r.status, body: await r.text() };
}, [p, method, body]);
const { replies, inputReady, sendChat, passIntro, childLogin, stillInLesson } = require('./child_steps.cjs')(F);
async function parentLogin(p) {
  await p.goto(F.ui + '/'); await p.getByPlaceholder(/password/i).fill(PARENT_PASSWORD);
  await p.getByRole('button', { name: /Enter as Parent/ }).click(); await p.waitForURL(/setup|pod/, { timeout: 30000 });
}
// Diagnostic only (the macOS WebKit reload crash): what each page holds just
// before a reload. Every request still in flight of ANY kind, the last 4xx/5xx
// responses with their paths, and the page's own history, Navigation API and
// service-worker state. It logs and never calls check(), so no row's result
// changes. Paths only, never an origin; the sample learners are not people.
function trackPage(pg) {
  const inflight = new Set(), bad = [];
  const pathOf = u => u.replace(/^https?:\/\/[^/]+/, '').slice(0, 120);
  pg.on('request', r => inflight.add(r));
  pg.on('requestfinished', r => inflight.delete(r)); pg.on('requestfailed', r => inflight.delete(r));
  pg.on('response', r => { if (r.status() >= 400) { bad.push(`${r.status()} ${r.request().method()} ${pathOf(r.url())}`); if (bad.length > 10) bad.shift(); } });
  return { inflight, bad, pathOf };
}
async function logPrestate(pg, who, label, t) {
  const state = await pg.evaluate(async () => {
    const nav = 'navigation' in window ? {
      entries: navigation.entries().length, index: navigation.currentEntry?.index ?? null,
      url: navigation.currentEntry?.url ? new URL(navigation.currentEntry.url).pathname : null,
      transition: !!navigation.transition,
    } : null;
    const regs = await navigator.serviceWorker?.getRegistrations?.().catch(() => null);
    return { history: history.length, nav, sw: { controller: !!navigator.serviceWorker?.controller, regs: regs ? regs.length : null },
             ready: document.readyState, visible: document.visibilityState };
  }).catch(e => ({ error: String(e.message || e).slice(0, 120) }));
  const inflight = [...t.inflight].map(r => `${r.method()} ${r.resourceType()} ${t.pathOf(r.url())}`);
  console.log(`PRESTATE ${who} ${label} state=${JSON.stringify(state)} inflight_any=${JSON.stringify(inflight)} bad=${JSON.stringify(t.bad)}`);
}
// Diagnostic only: the Navigation API's view of this page at a named moment.
// On macOS WebKit the child page's navigation.currentEntry goes stale (URL "/"
// while the page is on /session) and then null before the crashing reload, so
// this marks WHEN it diverges from the real session history. Logs only.
async function logNav(pg, who, label) {
  const s = await pg.evaluate(() => ({
    path: location.pathname, history: history.length,
    nav: 'navigation' in window ? { entries: navigation.entries().length, index: navigation.currentEntry?.index ?? null,
      url: navigation.currentEntry?.url ? new URL(navigation.currentEntry.url).pathname : null } : null,
  })).catch(e => ({ error: String(e.message || e).slice(0, 120) }));
  console.log(`NAVSTATE ${who} ${label} ${JSON.stringify(s)}`);
}
// Ticks a checkbox and confirms it stayed ticked. On mobile WebKit a tap on
// the setup page sometimes left the box unticked ("Clicking the checkbox did
// not change its state", #936/#943/#945). Each retry is logged with the
// navigation state, so a page that resets itself shows up in the log rather
// than being hidden by the retry.
//
// It waits for the box itself, not for 'networkidle'. Measured 2026-12-06 on
// the mobile journeys: the Setup page never reaches Playwright's network-idle
// state (requests begun at load, among them answered fetches whose bodies are
// never marked finished, stay counted as open), so that wait always ran its
// full 15 s and returned nothing. Each save tried twice cost 30 s of dead
// time, which widened the window for other parents' saves to collide.
async function tick(pg, who, box, label) {
  await box.waitFor({ state: 'visible', timeout: 15000 });
  for (let attempt = 1; attempt <= 3; attempt++) {
    if (await box.isChecked()) return;
    await box.scrollIntoViewIfNeeded();
    try { await box.check({ timeout: 10000 }); return; } catch (e) {
      console.log(`TICK_RETRY ${who} ${label} attempt=${attempt} ${String(e.message || e).split('\n')[0].slice(0, 120)}`);
      await logNav(pg, who, `tick_retry_${label}`);
      if (attempt === 3) throw e;
      await pg.waitForTimeout(500);
    }
  }
}
// Saves Setup the way a parent does. Setup sends the whole household with the
// version of each plan it read (homeschool-api/routers/pod.py), so when
// another journey's parent saved after this page loaded the save is refused
// with 409 config_changed_elsewhere and nothing is written. The parent then
// presses the page's own Reload button, redoes what they changed (`prepare`)
// and saves again: the recovery the page offers, driven through the real UI.
//
// How many tries: every parent journey in this run that saves Setup may save
// at the same moment, and each refusal means another one's save committed
// (the server writes with a guarded UPDATE), so a parent can be refused at
// most once for each OTHER saver. The budget is therefore the number of
// savers, not a fixed 4: with six parents, three essay parents and the
// enrichment parent saving one household, the iPad parent in the #1014 run
// was refused four times and the helper gave up while others were still
// committing. A save that is refused more often than that, or never answered,
// throws with what actually happened, instead of the caller waiting 30 s for
// a page change that cannot come. Each try is logged under the real user.
// Returns the accepted POST /pod/configs response.
const SETUP_SAVERS = N + Object.keys(F.essayists || {}).length + (F.enrichment ? 1 : 0);
async function saveSetup(p, who, prepare) {
  for (let attempt = 1; attempt <= SETUP_SAVERS; attempt++) {
    await prepare();
    const isSave = r => r.url().includes('/api/pod/configs') && r.request().method() === 'POST';
    const sent = p.waitForRequest(r => r.url().includes('/api/pod/configs') && r.method() === 'POST', { timeout: 30000 })
      .then(() => true).catch(() => false);
    const save = p.waitForResponse(isSave, { timeout: 30000 }).catch(() => null);
    const t0 = now();
    await p.getByRole('button', { name: /Open Pod Dashboard|Begin Session with Bede/ }).click();
    const r = await save;
    const wasSent = await sent;
    console.log(`SETUP_SAVE ${who} attempt=${attempt}/${SETUP_SAVERS} sent=${wasSent} status=${r ? r.status() : 'none'} ms=${now() - t0}`);
    if (!r) {
      await logNav(p, who, 'setup_save_unanswered');
      await p.screenshot({ path: path.join(OUT, `fail-${who}-setup.png`), fullPage: true }).catch(() => {});
      throw new Error(wasSent ? 'POST /pod/configs sent, no response within 30 s'
        : 'POST /pod/configs never sent within 30 s of pressing Save');
    }
    if (r.status() !== 409) return r;
    const body = await r.json().catch(() => null);
    const code = body && body.detail && body.detail.error;
    if (code !== 'config_changed_elsewhere') return r;
    console.log(`SETUP_CHANGED_ELSEWHERE ${who} attempt=${attempt} students=${JSON.stringify(body.detail.students || [])}`);
    await p.getByTestId('setup-changed-elsewhere').waitFor({ timeout: 15000 });
    await p.getByRole('button', { name: 'Reload the latest plan' }).click();
    await p.getByTestId('setup-changed-elsewhere').waitFor({ state: 'detached', timeout: 30000 });
  }
  throw new Error(`POST /pod/configs refused as changed elsewhere ${SETUP_SAVERS} times, more than there are other savers`);
}
async function openCoach(p, learner, viaPodSave, who = 'coach') {
  await p.goto(F.ui + '/setup'); await p.getByText(learner).first().waitFor({ timeout: 30000 });
  let status = 'not-saved';
  if (viaPodSave) {
    const r = await saveSetup(p, who, async () => {
      await tick(p, who, p.getByRole('checkbox', { name: /I understand that Bede is an AI assistant/ }), 'hitl');
      const household = p.getByRole('checkbox', { name: /I am the parent or legal guardian/ });
      if (await household.count()) await tick(p, who, household, 'household_consent');
    });
    status = r.status();
    if (![200, 201, 204].includes(status)) throw new Error(`POST /pod/configs -> ${status}`);
    await p.waitForURL(/pod|session/, { timeout: 30000 });
  }
  await p.goto(F.ui + '/progress?student=' + encodeURIComponent(learner));
  const card = p.getByRole('region', { name: 'Practice from a graded quiz' }); await card.waitFor({ timeout: 30000 });
  const s = card.getByRole('button', { name: 'Start' }); if (await s.count()) await s.click();
  return { card, status };
}
async function launch(name) {
  if (name === 'webkit') return pw.webkit.launch();
  if (name === 'firefox') return pw.firefox.launch();
  if (name === 'chromium') return pw.chromium.launch();
  return pw.chromium.launch({ channel: name });
}

async function parent(br, bname, i) {
  const who = `parent${i + 1}_${bname}`, learner = LEARNERS[i], file = ['quiz.jpg', 'quiz.png', 'quiz.pdf'][i % 3];
  const ctx = await br.newContext({ viewport: { width: 1366, height: 900 } }); const p = await ctx.newPage(); p.on('dialog', d => d.accept());
  const ptrack = trackPage(p);
  try {
    await step(who, 'sign_in', () => parentLogin(p));
    await logNav(p, who, 'after_sign_in');
    const { card, status } = await step(who, 'open_practice_coach', () => openCoach(p, learner, true, who));
    check(who, 'overlapping_pod_save_ok', [200, 201, 204].includes(status), `POST /pod/configs -> ${status}`);
    await card.locator('select').first().selectOption('history');
    await card.getByLabel('Photos or a PDF of the graded pages').setInputFiles(path.join(F.fixtures, file));
    await barrier('start'); await barrier('overlap');
    await step(who, 'upload_and_read', async () => { await card.getByRole('button', { name: 'Read the quiz' }).click(); await card.getByRole('button', { name: 'Confirm and plan practice' }).waitFor({ timeout: 120000 }); });
    const confirm = card.getByRole('button', { name: 'Confirm and plan practice' });
    check(who, 'planning_blocked_while_flagged', await confirm.isDisabled());
    await card.getByLabel("Teacher's correction for Ancient Egypt #2").fill('pharaoh');
    await card.getByRole('button', { name: 'Looks right' }).click();
    await card.getByLabel("Teacher's correction for Ancient Egypt #3").fill('papyrus');
    await step(who, 'review_and_plan', async () => { await confirm.click(); await card.getByRole('button', { name: 'Approve' }).waitFor({ timeout: 60000 }); });
    await barrier('save');
    await step(who, 'approve', async () => { await card.getByRole('button', { name: 'Approve' }).click(); await card.getByText('Approved.').waitFor({ timeout: 60000 }); });
    const s = JSON.parse((await apiCall(p, `/practice/${encodeURIComponent(learner)}/sets?status=approved`)).body);
    check(who, 'approved_set_saved_for_the_right_learner', s.length === 1, `${learner}: approved sets=${s.length}`);
  } catch (e) { check(who, 'journey_completed', false, e.message); await p.screenshot({ path: path.join(OUT, `fail-${who}.png`), fullPage: true }).catch(() => {}); release(['start', 'overlap', 'save']); }
  await waitFile('restarted').catch(() => {});
  await barrier('reopen');
  await step(who, 'reopen_after_restart', async () => {
    await logPrestate(p, who, 'reload_after_restart', ptrack);
    await p.reload(); if (await p.getByPlaceholder(/password/i).count()) await parentLogin(p);
    await openCoach(p, learner, false);
    const s = JSON.parse((await apiCall(p, `/practice/${encodeURIComponent(learner)}/sets?status=approved`)).body);
    check(who, 'approved_set_persisted_after_restart', s.length === 1, `approved sets=${s.length}`);
    check(who, 'child_answer_visible_to_parent_after_restart', Object.keys(s[0]?.observed_outcomes || {}).length >= 1, JSON.stringify(Object.keys(s[0]?.observed_outcomes || {})));
  }).catch(() => {});
  await ctx.close();
}

async function child(br, bname, i) {
  const who = `child${i + 1}_${bname}`, name = LEARNERS[i], sibling = LEARNERS[(i + 1) % N];
  const first = i === 0;
  // The first child blocks the app's service worker so the #794 transport retry can be observed with route().
  const ctx = await br.newContext({ viewport: { width: 1180, height: 820 }, ...(first ? { serviceWorkers: 'block' } : {}) });
  const c = await ctx.newPage(); c.on('dialog', d => d.accept());
  const ctrack = trackPage(c);
  // Record what the browser itself reports, so an engine-specific failure
  // (a WebKit page crash, a script error) is visible in the job log.
  c.on('pageerror', err => console.log(`PAGEERROR ${who}: ${String(err).slice(0, 300)}`));
  c.on('console', m => { if (m.type() === 'error' || m.type() === 'warning') console.log(`CONSOLE ${who} ${m.type()}: ${m.text().slice(0, 300)}`); });
  c.on('crash', () => console.log(`CRASH ${who} at ${c.url()}`));
  c.on('requestfailed', r => console.log(`REQFAIL ${who} ${r.method()} ${r.url().replace(/^https?:\/\/[^/]+/, '')} ${r.failure()?.errorText || ''}`));
  // Diagnostics for the macOS WebKit crash on reload after the API restart:
  // which streams were still open, and the last things the page said.
  const inflight = new Set(), recent = [];
  const streamy = r => /\/api\/(tutor\/(chat|speak)|voice\/stream)/.test(r.url());
  c.on('request', r => { if (streamy(r)) inflight.add(r); });
  c.on('requestfinished', r => inflight.delete(r)); c.on('requestfailed', r => inflight.delete(r));
  c.on('console', m => { recent.push(`${m.type()}: ${m.text().slice(0, 160)}`); if (recent.length > 8) recent.shift(); });
  let setId = null;
  try {
    await step(who, 'sign_in_and_session_start', () => childLogin(c, name));
    await logNav(c, who, 'after_sign_in');
    if (first) {
      let seen = 0, aborted = 0;
      await c.route(u => u.pathname.endsWith('/api/tutor/chat'), route => { seen++; if (!aborted) { aborted++; return route.abort('connectionreset'); } return route.continue(); });
      await step(who, 'lesson_turn_with_dropped_connection', () => sendChat(c, 'The river was the Nile.'));
      await c.unrouteAll({ behavior: 'ignoreErrors' });
      check(who, 'client_retry_recovers_dropped_connection', aborted === 1 && seen >= 2 && !/didn't reach me/.test(await c.locator('body').innerText()), `attempts=${seen} aborted=${aborted}`);
    } else if (i === 1) {
      // D-1 (#806): a one-second network drop while a turn is sent must
      // still deliver the turn. The app's service worker, which once answered
      // the failed send with a fake 200, is now retired (docs/RELIABILITY.md),
      // so this also checks no worker is left in control of the page.
      // navigator.serviceWorker.ready would never resolve with nothing
      // registered, so this asks for the registrations instead. Polled with
      // evaluate(), never waitForFunction(): waitForFunction does not await an
      // async predicate, so its Promise counts as true and the check passes
      // without ever looking (measured with Chromium on Playwright 1.56, and on
      // 1.63, the version CI pins).
      let noWorker = false;
      for (let k = 0; k < 20 && !noWorker; k++) {
        noWorker = await c.evaluate(async () => !navigator.serviceWorker?.controller
          && ((await navigator.serviceWorker?.getRegistrations?.()) ?? []).length === 0);
        if (!noWorker) await c.waitForTimeout(500);
      }
      check(who, 'no_service_worker_in_control', noWorker);
      await step(who, 'lesson_turn_through_network_blip', async () => {
        const n = await replies(c); await inputReady(c);
        const ta = c.locator('textarea').last(); await ta.fill('The river was the Nile.');
        await ctx.setOffline(true); await ta.press('Enter');
        await c.waitForTimeout(1000); await ctx.setOffline(false);
        await c.waitForFunction(n => (document.body.innerText.match(/STUB-TUTOR/g) || []).length >= n, n + 1, { timeout: 60000 });
        await inputReady(c);
      });
      check(who, 'turn_survives_network_blip', true);
    } else {
      await step(who, 'lesson_turn_1', () => sendChat(c, 'The river was the Nile.'));
    await logNav(c, who, 'after_lesson_turn_1');
    }
    await barrier('start'); await barrier('overlap');
    await step(who, 'lesson_turn_overlapped', () => sendChat(c, 'Farmers planted after the flood.'));
    await logNav(c, who, 'after_overlapped_turn');
    if (N > 1) {
      const a = await apiCall(c, `/pod/configs/${encodeURIComponent(sibling)}`);
      const d = await apiCall(c, `/practice/${encodeURIComponent(sibling)}/delivery`);
      check(who, 'sibling_data_refused', a.status >= 400 && d.status >= 400, `config ${a.status}, practice ${d.status}`);
    await logNav(c, who, 'after_sibling_check');
    }
    await waitFor('save');
    const sec = c.getByRole('region', { name: 'A practice question your parent approved' });
    await step(who, 'receive_approved_practice', async () => {
      for (let k = 0; k < 90 && !setId; k++) { const r = JSON.parse((await apiCall(c, `/practice/${encodeURIComponent(name)}/delivery`)).body || '[]'); if (Array.isArray(r) && r.length) setId = r[0].id; else await c.waitForTimeout(1000); }
      if (!setId) throw new Error('no approved set');
      await logPrestate(c, who, 'first_reload', ctrack);
      await c.reload(); await passIntro(c);
      const chk = c.getByRole('button', { name: 'Check for approved practice' }); if (await chk.count()) await chk.click();
      await sec.waitFor({ timeout: 30000 });
    });
    await logNav(c, who, 'after_first_reload');
    await step(who, 'answer_practice_item', async () => {
      const n = await replies(c);
      const o = c.waitForResponse(r => r.url().includes('/outcomes') && r.request().method() === 'POST', { timeout: 30000 });
      await sec.getByLabel('Your answer').fill('pharaoh'); await sec.getByRole('button', { name: 'Send my answer to Bede' }).click();
      const r = await o; if (r.status() !== 200) throw new Error('outcome ' + r.status());
      await c.waitForFunction(n => (document.body.innerText.match(/STUB-TUTOR/g) || []).length >= n, n + 1, { timeout: 90000 });
    });
    await logNav(c, who, 'after_practice_answer');
  } catch (e) {
    // Screenshots live in an artifact not every reader can download, so say what was on screen.
    const screen = (await c.locator('body').innerText().catch(() => '')).replace(/\s+/g, ' ').slice(0, 400);
    console.log(`SCREEN ${who} at ${c.url()}: ${screen}`);
    check(who, 'journey_completed', false, e.message); await c.screenshot({ path: path.join(OUT, `fail-${who}.png`), fullPage: true }).catch(() => {}); release(['start', 'overlap']); }
  barrier('answer_done');
  if (first) {
    // Restart the service while this child's reply is streaming.
    await waitFor('answer_done'); await inputReady(c).catch(() => {});
    const resp = c.waitForResponse(r => r.url().includes('/api/tutor/chat'), { timeout: 60000 });
    const ta = c.locator('textarea').last(); await ta.fill('What happened after the flood?'); await ta.press('Enter');
    await resp.catch(() => {}); fs.writeFileSync(path.join(CTL, 'restart'), '1'); const tk = now();
    await c.waitForFunction(() => /didn't reach me|lost the connection|went wrong|try again|request failed/i.test(document.body.innerText), null, { timeout: 90000 })
      .then(() => check(who, 'midstream_restart_shows_plain_message', true, `${now() - tk}ms after kill`))
      .catch(() => check(who, 'midstream_restart_shows_plain_message', false, 'nothing shown in 90s'));
  }
  await waitFile('restarted').catch(e => check(who, 'restart_observed', false, e.message));
  await logNav(c, who, 'after_restart_observed');
  await barrier('reopen');
  await step(who, 'reopen_after_restart', async () => {
    const at = c.url();
    const media = await c.evaluate(() => ({
      playing: [...document.querySelectorAll('audio,video')].filter(m => !m.paused).length,
      speaking: !!window.speechSynthesis?.speaking,
    })).catch(e => ({ error: e.message }));
    console.log(`PRERELOAD ${who} inflight=${JSON.stringify([...inflight].map(r => `${r.method()} ${r.url().replace(/^https?:\/\/[^/]+/, '')}`))} media=${JSON.stringify(media)} recent=${JSON.stringify(recent)}`);
    await c.screenshot({ path: path.join(OUT, `prereload-${who}.png`) }).catch(() => {});
    await logPrestate(c, who, 'reload_after_restart', ctrack);
    try { await c.reload(); } catch (e) {
      // Control, diagnostic only: does a NEW page in the same context load
      // this lesson? Yes means the crash is tied to tearing this page down;
      // no means the engine or runner. The step still fails either way.
      if (/crash/i.test(e.message)) {
        const fresh = await ctx.newPage();
        const outcome = await (async () => {
          // A new tab has no sessionStorage, so it signs in, as a person would.
          await fresh.goto(at); await childLogin(fresh, name);
          await sendChat(fresh, 'Checking the lesson after a reload crash.');
          return 'new page loaded and a lesson turn completed';
        })().catch(err => `new page failed: ${err.message.slice(0, 160)}`);
        console.log(`CONTROL ${who} after reload crash: ${outcome}`);
        await fresh.close().catch(() => {});
      }
      throw e;
    }
    if (await stillInLesson(c)) await passIntro(c); else await childLogin(c, name);
  }).catch(() => {});
  await step(who, 'lesson_turn_after_restart', () => sendChat(c, 'One more thing about Egypt.')).catch(() => {});
  if (setId) try {
    const r = JSON.parse((await apiCall(c, `/practice/${encodeURIComponent(name)}/delivery`)).body || '[]').find(x => x.id === setId);
    check(who, 'answer_persisted_after_restart', r && r.completed_indices.length >= 1, JSON.stringify(r?.completed_indices));
    const again = await apiCall(c, `/practice/${encodeURIComponent(name)}/sets/${setId}/outcomes`, 'POST', { item_index: r?.completed_indices?.[0] ?? 0, response: 'pharaoh' });
    check(who, 'answer_retry_is_idempotent', again.status === 200 && /"already_recorded":\s*true/.test(again.body), `${again.status} ${again.body.slice(0, 80)}`);
  } catch (e) { check(who, 'answer_persisted_after_restart', false, e.message); }
  await ctx.close().catch(() => {});
}


// No horizontal page scroll: a layout that only works at desktop width is a
// usability failure on a phone even when every button still technically works.
const noHorizontalScroll = pg => pg.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1);

async function mobileParent(br, dev, i) {
  const who = `parent${i + 1}_${dev.replace(/\s+/g, '_')}`, learner = LEARNERS[i];
  const ctx = await br.newContext({ ...pw.devices[dev] }); const p = await ctx.newPage(); p.on('dialog', d => d.accept());
  try {
    await step(who, 'sign_in', () => parentLogin(p));
    check(who, 'setup_no_horizontal_scroll', await noHorizontalScroll(p));
    const { card, status } = await step(who, 'open_practice_coach', () => openCoach(p, learner, true, who));
    check(who, 'overlapping_pod_save_ok', [200, 201, 204].includes(status), `POST /pod/configs -> ${status}`);
    check(who, 'progress_no_horizontal_scroll', await noHorizontalScroll(p));
    await card.locator('select').first().selectOption('history');
    await card.getByLabel('Photos or a PDF of the graded pages').setInputFiles(path.join(F.fixtures, ['quiz.jpg', 'quiz.png', 'quiz.pdf'][i % 3]));
    await step(who, 'upload_and_read', async () => { await card.getByRole('button', { name: 'Read the quiz' }).click(); await card.getByRole('button', { name: 'Confirm and plan practice' }).waitFor({ timeout: 120000 }); });
    const confirm = card.getByRole('button', { name: 'Confirm and plan practice' });
    check(who, 'planning_blocked_while_flagged', await confirm.isDisabled());
    await card.getByLabel("Teacher's correction for Ancient Egypt #2").fill('pharaoh');
    await card.getByRole('button', { name: 'Looks right' }).click();
    await card.getByLabel("Teacher's correction for Ancient Egypt #3").fill('papyrus');
    await step(who, 'review_and_plan', async () => { await confirm.click(); await card.getByRole('button', { name: 'Approve' }).waitFor({ timeout: 60000 }); });
    await step(who, 'approve', async () => { await card.getByRole('button', { name: 'Approve' }).click(); await card.getByText('Approved.').waitFor({ timeout: 60000 }); });
    const s = JSON.parse((await apiCall(p, `/practice/${encodeURIComponent(learner)}/sets?status=approved`)).body);
    check(who, 'approved_set_saved_for_the_right_learner', s.length === 1, `${learner}: approved sets=${s.length}`);
    await step(who, 'log_out', async () => {
      await p.goto(F.ui + '/setup'); await p.getByRole('button', { name: 'Log out' }).first().click();
      await p.getByPlaceholder(/password/i).waitFor({ timeout: 30000 });
    });
    // After logging out, going back to the parent pages must not show any
    // learner in the household, and nothing must remain that could
    // authenticate a request. The pages are opened WITHOUT a ?student= in the
    // URL: the login page legitimately echoes a name the visitor typed into
    // the link itself, which is not stored data.
    let shown = [];
    for (const page of ['/setup', '/pod', '/progress']) {
      await p.goto(F.ui + page); await p.waitForLoadState('networkidle').catch(() => {});
      const body = await p.locator('body').innerText();
      shown.push(...LEARNERS.filter(n => body.includes(n)).map(n => `${page}:${n}`));
    }
    const token = await p.evaluate(() => Object.keys(sessionStorage).some(k => { try { return !!JSON.parse(sessionStorage.getItem(k))?.state?.token } catch { return false } }));
    // A roster left in browser storage is stale data even when no page shows it.
    const stored = await p.evaluate(names => { const all = Object.keys(sessionStorage).map(k => sessionStorage.getItem(k)).join(' ') + ' ' + Object.keys(localStorage).map(k => localStorage.getItem(k)).join(' '); return names.filter(n => all.includes(n)); }, LEARNERS);
    check(who, 'logged_out_no_stale_content', !shown.length && !token && !stored.length,
      `learners shown=${JSON.stringify(shown)} stored=${JSON.stringify(stored)} token=${token}`);
  } catch (e) { check(who, 'journey_completed', false, e.message); await p.screenshot({ path: path.join(OUT, `fail-${who}.png`), fullPage: true }).catch(() => {}); }
  await ctx.close();
}

async function mobileChild(br, dev, i) {
  const who = `child${i + 1}_${dev.replace(/\s+/g, '_')}`, name = LEARNERS[i];
  const ctx = await br.newContext({ ...pw.devices[dev] }); const c = await ctx.newPage(); c.on('dialog', d => d.accept());
  c.on('pageerror', err => console.log(`PAGEERROR ${who}: ${String(err).slice(0, 300)}`));
  try {
    await step(who, 'sign_in_and_session_start', () => childLogin(c, name));
    await step(who, 'lesson_turn', () => sendChat(c, 'The river was the Nile.'));
    check(who, 'session_no_horizontal_scroll', await noHorizontalScroll(c));
    const inView = await c.evaluate(() => { const t = [...document.querySelectorAll('textarea')].pop(); if (!t) return false; const r = t.getBoundingClientRect(); return r.bottom <= window.innerHeight + 1 && r.top >= 0; });
    check(who, 'answer_box_visible_after_reply', inView);
  } catch (e) {
    const screen = (await c.locator('body').innerText().catch(() => '')).replace(/\s+/g, ' ').slice(0, 400);
    console.log(`SCREEN ${who} at ${c.url()}: ${screen}`);
    check(who, 'journey_completed', false, e.message); await c.screenshot({ path: path.join(OUT, `fail-${who}.png`), fullPage: true }).catch(() => {}); }
  await ctx.close().catch(() => {});
}


// ── Boundary profile: known failure classes, asserted at the edge ──────────
// Each check names a boundary this codebase has already got wrong or guards
// explicitly (CLAUDE.md, docs/SECURITY.md): an open redirect after login, a
// wrong password reported as an expired session, a rejected token that logs
// out silently, a back button that shows the household after logout, an
// oversized or non-image upload, a double-tapped approval, a blank or
// over-long message, a child reaching parent pages, text at 200%, and the
// account-recovery route staying reachable while the parent is locked out.
const tokenIn = pg => pg.evaluate(() => Object.keys(sessionStorage).some(k => { try { return !!JSON.parse(sessionStorage.getItem(k))?.state?.token } catch { return false } }));
// The refusal checks compare the stub's reading count before and after, and
// every browser's parent shares one stub. One parent's real reading landing in
// another's window counted as a read of a refused file (status=422 reads=1 on
// 1e755825). Sections that read or count readings take turns.
let readingTurn = Promise.resolve();
const readingExclusive = fn => { const run = readingTurn.then(fn); readingTurn = run.catch(() => {}); return run; };
const stubCount = kind => { try { return fs.readFileSync(path.join(OUT, 'stub.jsonl'), 'utf8').split('\n').filter(l => l.includes(`"kind": "${kind}"`)).length; } catch { return 0; } };
const appFetch = (pg, p, method = 'GET', body, auth = true) => pg.evaluate(async ([p, method, body, auth]) => {
  let tok = null; if (auth) for (const k of Object.keys(sessionStorage)) { try { const v = JSON.parse(sessionStorage.getItem(k)); if (v?.state?.token) tok = v.state.token } catch {} }
  const h = { 'Content-Type': 'application/json' }; if (tok) h.Authorization = 'Bearer ' + tok;
  const r = await fetch('/api' + p, { method, headers: h, body: body ? JSON.stringify(body) : undefined });
  return { status: r.status, body: (await r.text()).slice(0, 300) };
}, [p, method, body, auth]);
const SESSION_ENDED = "Your session ended, so you'll need to sign in again.";

async function boundaryParent(br, bname, i) {
  const who = `parent${i + 1}_${bname}`, learner = LEARNERS[i];
  const fresh = async () => { const ctx = await br.newContext({ viewport: { width: 1366, height: 900 } }); const p = await ctx.newPage(); p.on('dialog', d => d.accept()); return [ctx, p]; };
  const origin = new URL(F.ui).origin;
  try {
    // 1. Open redirect after login (utils/safeRedirect.ts).
    const escaped = [];
    for (const target of ['https://example.invalid/x', '//example.invalid/x', '/\\example.invalid', 'javascript:alert(1)']) {
      const [ctx, p] = await fresh();
      await p.goto(F.ui + '/?returnTo=' + encodeURIComponent(target));
      await p.getByPlaceholder(/password/i).fill(PARENT_PASSWORD);
      await p.getByRole('button', { name: /Enter as Parent/ }).click();
      await p.waitForURL(u => !/\/$/.test(u.pathname) || u.origin !== origin, { timeout: 30000 }).catch(() => {});
      const u = new URL(p.url()); if (u.origin !== origin) escaped.push(`${target} -> ${u.origin}`);
      await ctx.close();
    }
    check(who, 'open_redirect_refused', !escaped.length, escaped.join('; '));

    // 2. A wrong password is a plain error, never "your session ended", and leaves no token.
    {
      const [ctx, p] = await fresh();
      await p.goto(F.ui + '/'); await p.getByPlaceholder(/password/i).fill('not-the-password-' + i);
      const resp = p.waitForResponse(r => r.url().includes('/api/auth/login'), { timeout: 30000 });
      await p.getByRole('button', { name: /Enter as Parent/ }).click(); const r = await resp;
      await p.waitForTimeout(800);
      const body = await p.locator('body').innerText();
      check(who, 'wrong_password_plain_error', r.status() === 401 && new URL(p.url()).pathname === '/' && !(await tokenIn(p)) && !body.includes(SESSION_ENDED) && /invalid|incorrect|wrong|failed/i.test(body),
        `status=${r.status()} path=${new URL(p.url()).pathname} expiredNotice=${body.includes(SESSION_ENDED)}`);
      await ctx.close();
    }

    // 3. A token the server rejects logs out WITH a notice (utils/logoutNotice.ts), not silently.
    {
      const [ctx, p] = await fresh();
      await parentLogin(p);
      await p.evaluate(() => { for (const k of Object.keys(sessionStorage)) { try { const v = JSON.parse(sessionStorage.getItem(k)); if (v?.state?.token) { v.state.token = 'invalid.token.value'; sessionStorage.setItem(k, JSON.stringify(v)); } } catch {} } });
      await p.goto(F.ui + '/setup');
      const shown = await p.getByText(SESSION_ENDED).waitFor({ timeout: 30000 }).then(() => true).catch(() => false);
      check(who, 'invalid_token_logs_out_with_notice', shown && !(await tokenIn(p)), `notice=${shown}`);
      await ctx.close();
    }

    // 4. Back after logout must not bring the household back on screen.
    {
      const [ctx, p] = await fresh();
      // Setup is where a returning parent's household loads (GET /pod/configs).
      await parentLogin(p); await p.goto(F.ui + '/setup'); await p.getByText(learner).first().waitFor({ timeout: 30000 });
      await p.getByRole('button', { name: 'Log out' }).first().click(); await p.getByPlaceholder(/password/i).waitFor({ timeout: 30000 });
      await p.goBack().catch(() => {}); await p.waitForTimeout(1500);
      const body = await p.locator('body').innerText();
      const shown = LEARNERS.filter(n => body.includes(n));
      check(who, 'back_after_logout_shows_no_household', !shown.length && !(await tokenIn(p)), `shown=${JSON.stringify(shown)} at ${new URL(p.url()).pathname}`);
      await ctx.close();
    }

    // 5-7. Upload boundaries and a double-tapped approval, on the real Practice Coach.
    const [ctx, p] = await fresh();
    await step(who, 'sign_in', () => parentLogin(p));
    // The Practice Coach card appears once the parent turns it on in Setup (the pod save).
    const { card } = await step(who, 'open_practice_coach', () => openCoach(p, learner, true, who));
    await card.locator('select').first().selectOption('history');
    const input = card.getByLabel('Photos or a PDF of the graded pages');
    await readingExclusive(async () => {
    const readsBefore = stubCount('reading');
    await input.setInputFiles(path.join(F.fixtures, 'oversize.jpg'));
    const big = await card.getByText(/larger than 25 MB/).waitFor({ timeout: 10000 }).then(() => true).catch(() => false);
    check(who, 'oversize_upload_refused_before_send', big && stubCount('reading') === readsBefore, `message=${big}`);

    await input.setInputFiles(path.join(F.fixtures, 'not-an-image.png'));
    const sent = p.waitForResponse(r => /\/api\/practice\//.test(r.url()) && r.request().method() === 'POST', { timeout: 30000 }).catch(() => null);
    await card.getByRole('button', { name: 'Read the quiz' }).click().catch(() => {});
    const r = await sent; await p.waitForTimeout(1000);
    const reviewing = await card.getByRole('button', { name: 'Confirm and plan practice' }).count();
    check(who, 'unsupported_upload_refused_without_reading', !reviewing && stubCount('reading') === readsBefore && (r === null || r.status() >= 400),
      `status=${r ? r.status() : 'not sent'} reads=${stubCount('reading') - readsBefore}`);
    });

    await input.setInputFiles(path.join(F.fixtures, 'quiz.png'));
    await readingExclusive(() => step(who, 'upload_and_read', async () => { await card.getByRole('button', { name: 'Read the quiz' }).click(); await card.getByRole('button', { name: 'Confirm and plan practice' }).waitFor({ timeout: 120000 }); }));
    await card.getByLabel("Teacher's correction for Ancient Egypt #2").fill('pharaoh');
    await card.getByRole('button', { name: 'Looks right' }).click();
    await card.getByLabel("Teacher's correction for Ancient Egypt #3").fill('papyrus');
    await step(who, 'review_and_plan', async () => { await card.getByRole('button', { name: 'Confirm and plan practice' }).click(); await card.getByRole('button', { name: 'Approve' }).waitFor({ timeout: 60000 }); });
    // The card may say "Approved." more than once after a double tap; the
    // assertion that matters is what the server holds, so wait for the first.
    await step(who, 'double_tap_approve', async () => { await card.getByRole('button', { name: 'Approve' }).dblclick(); await card.getByText('Approved.').first().waitFor({ timeout: 60000 }); });
    await p.waitForTimeout(1500);
    const shown = await card.getByText('Approved.').count();
    const sets = JSON.parse((await apiCall(p, `/practice/${encodeURIComponent(learner)}/sets?status=approved`)).body);
    check(who, 'double_approve_single_set', sets.length === 1, `approved sets=${sets.length} "Approved." shown ${shown}x`);
    await ctx.close();
  } catch (e) { check(who, 'journey_completed', false, e.message); }
}

async function boundaryChild(br, bname, i) {
  const who = `child${i + 1}_${bname}`, name = LEARNERS[i], sibling = LEARNERS[(i + 1) % LEARNERS.length];
  const ctx = await br.newContext({ viewport: { width: 1180, height: 820 } }); const c = await ctx.newPage(); c.on('dialog', d => d.accept());
  let chatPosts = 0; c.on('request', r => { if (r.url().includes('/api/tutor/chat') && r.method() === 'POST') chatPosts++; });
  try {
    await step(who, 'sign_in_and_session_start', () => childLogin(c, name));
    // A blank message is not sent.
    await inputReady(c); const before = chatPosts;
    const ta = c.locator('textarea').last(); await ta.fill('   \n  '); await ta.press('Enter'); await c.waitForTimeout(2000);
    check(who, 'blank_message_not_sent', chatPosts === before, `posts=${chatPosts - before}`);
    // Longer than the API accepts (child_message max 6000): the child sees the
    // plain error, nothing is sent to the model, the connection is not blamed,
    // and the words stay in the box.
    await ta.fill('');
    const long = 'The river Nile flooded every year and farmers planted after the flood. '.repeat(120).slice(0, 6500);
    const n = await replies(c); await ta.fill(long); await ta.press('Enter');
    await c.waitForFunction(n => (document.body.innerText.match(/STUB-TUTOR/g) || []).length > n || /exceeded the available size|couldn't|could not|too long|failed|try again|check your connection/i.test(document.body.innerText), n, { timeout: 60000 }).catch(() => {});
    await c.waitForTimeout(1000);
    const body = await c.locator('body').innerText();
    const replied = (body.match(/STUB-TUTOR/g) || []).length > n;
    const shown = /exceeded the available size for processing/i.test(body);
    const blamesConnection = /lost the connection|check your connection|connection (failed|error|problem)/i.test(body);
    const kept = (await ta.inputValue()).length > 0 || body.includes(long.slice(0, 200));
    const usable = await c.evaluate(() => { const t = [...document.querySelectorAll('textarea')].pop(); return !!t && !t.disabled; });
    check(who, 'overlong_message_handled_plainly', usable && shown && kept && !replied && !blamesConnection,
      `shownPlainError=${shown} replied=${replied} blamesConnection=${blamesConnection} wordsKept=${kept} usable=${usable}`);
    // A child cannot use the parent's pages or API.
    const list = await appFetch(c, '/pod/configs');
    const other = await appFetch(c, `/practice/${encodeURIComponent(sibling)}/sets?status=approved`);
    await c.goto(F.ui + '/setup'); await c.waitForTimeout(1500);
    const page = await c.locator('body').innerText();
    check(who, 'child_cannot_open_parent_pages', list.status >= 400 && other.status >= 400 && !page.includes('Practice from a graded quiz') && !page.includes(sibling),
      `GET /pod/configs ${list.status}, sibling sets ${other.status}, sibling shown=${page.includes(sibling)}`);
    await ctx.close();
    // Text at the largest step (200%) on a phone-width screen keeps the page from scrolling sideways.
    const ctx2 = await br.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true });
    await ctx2.addInitScript(() => { try { localStorage.setItem('bede-text-scale', '200') } catch {} });
    const c2 = await ctx2.newPage(); c2.on('dialog', d => d.accept());
    c2.on('pageerror', err => console.log(`PAGEERROR ${who}@200%: ${String(err).slice(0, 300)}`));
    c2.on('crash', () => console.log(`CRASH ${who}@200% at ${c2.url()}`));
    c2.on('console', m => { if (m.type() === 'error') console.log(`CONSOLE ${who}@200% error: ${m.text().slice(0, 300)}`); });
    const chat200 = [];
    c2.on('response', r => { if (r.url().includes('/api/tutor/chat')) chat200.push(r.status()); });
    c2.on('requestfailed', r => { if (r.url().includes('/api/tutor/chat')) chat200.push(`failed:${r.failure()?.errorText || ''}`); });
    // What the page itself showed, not the first context's (already closed) screen.
    const describe = async (pg, label) => {
      // innerText is what is rendered; textContent includes what is clipped or
      // hidden. Bede's reply in textContent but not innerText means it arrived
      // and is not visible; in neither means it never arrived.
      const d = await pg.evaluate(() => {
        const list = [...document.querySelectorAll('.overflow-y-auto')].map(e => Math.round(e.getBoundingClientRect().height));
        return { text: document.body.innerText.replace(/\s+/g, ' ').slice(0, 300), root: document.getElementById('root')?.innerHTML.length ?? -1,
          fontSize: getComputedStyle(document.documentElement).fontSize, replyRendered: /STUB-TUTOR/.test(document.body.innerText),
          replyInDom: /STUB-TUTOR/.test(document.body.textContent || ''), scrollAreaHeights: list, viewport: [innerWidth, innerHeight] };
      }).catch(e => ({ error: String(e).slice(0, 200) }));
      console.log(`SCREEN ${who}${label} at ${pg.url()}: ${JSON.stringify(d)} chatResponses=${JSON.stringify(label === '@200%' ? chat200 : 'n/a')}`);
    };
    try {
      await step(who, 'sign_in_at_200_percent', () => childLogin(c2, name));
    } catch (e) {
      await describe(c2, '@200%');
      // Diagnosis only (not a check): the same phone-sized, touch context
      // without the 200% setting, to tell a text-scale fault from an engine one.
      const ctl = await br.newContext({ viewport: { width: 390, height: 844 }, hasTouch: true }); const cp = await ctl.newPage();
      const ok = await childLogin(cp, name).then(() => true).catch(() => false);
      console.log(`CONTROL ${who} phone-size without 200%: sign-in ${ok ? 'succeeded' : 'failed'}`);
      if (!ok) await describe(cp, '@control');
      await ctl.close().catch(() => {});
      await ctx2.close().catch(() => {});
      throw e;
    }
    const scale = await c2.evaluate(() => getComputedStyle(document.documentElement).fontSize);
    check(who, 'text_scale_200_no_horizontal_scroll', await noHorizontalScroll(c2), `root font-size ${scale}`);
    // The conversation must stay readable: at 175% on a phone (the old top
    // step), the practice card once squeezed the message area to 56 px, so Bede's replies were in
    // the page but not in view (WebKit's innerText exposed it; Chrome's did not).
    // The detail names every sibling's height so a failure says what took the room.
    const layout = await c2.evaluate(() => {
      const el = document.querySelector('[data-chat-messages]');
      if (!el) return { area: -1, vh: innerHeight, parts: 'no message area' };
      const parts = [];
      for (let node = el; node && node !== document.body; node = node.parentElement) {
        for (const sib of node.parentElement ? node.parentElement.children : []) {
          if (sib === node) continue;
          const h = Math.round(sib.getBoundingClientRect().height);
          if (h > 0) parts.push(`${sib.tagName.toLowerCase()}${sib.getAttribute('aria-label') ? `[${sib.getAttribute('aria-label')}]` : ''}=${h}`);
        }
      }
      return { area: Math.round(el.getBoundingClientRect().height), vh: innerHeight, parts: parts.join(' ') };
    });
    check(who, 'conversation_visible_at_200', layout.area >= layout.vh * 0.25,
      `message area ${layout.area}px of ${layout.vh}px; beside it: ${layout.parts}`);
    await ctx2.close();
  } catch (e) {
    if (!c.isClosed()) {
      const screen = (await c.locator('body').innerText().catch(() => '')).replace(/\s+/g, ' ').slice(0, 300);
      console.log(`SCREEN ${who} at ${c.url()}: ${screen}`);
    }
    check(who, 'journey_completed', false, e.message); await ctx.close().catch(() => {});
  }
}

// Runs LAST and once: locking the parent out would break every other journey.
async function boundaryLockout(br) {
  const who = 'lockout';
  const ctx = await br.newContext(); const p = await ctx.newPage();
  try {
    await p.goto(F.ui + '/');
    let locked = null, tries = 0;
    for (; tries < 15 && !locked; tries++) {
      const r = await appFetch(p, '/auth/login', 'POST', { role: 'parent', credential: 'wrong-' + tries }, false);
      if (r.status === 429) locked = r;
    }
    check(who, 'parent_locked_after_repeated_failures', !!locked, `after ${tries} attempts: ${locked ? locked.body.slice(0, 80) : 'never locked'}`);
    const right = await appFetch(p, '/auth/login', 'POST', { role: 'parent', credential: PARENT_PASSWORD }, false);
    check(who, 'locked_parent_refused_even_with_right_password', right.status === 429, `status=${right.status}`);
    // The burst that tripped the lockout must not also block the way back in.
    const rec = await appFetch(p, '/auth/recovery/methods', 'GET', null, false);
    check(who, 'recovery_reachable_while_locked', rec.status === 200, `GET /auth/recovery/methods ${rec.status}`);
  } catch (e) { check(who, 'journey_completed', false, e.message); }
  await ctx.close();
}

// ── Essay Studio (grades 3-12): the child writes, the parent approves ─────────
// After the other journeys, so the household they edit is unchanged while
// those run. run_journeys.py seeds two writers per browser (or device) when
// asked through ctl/seed_essay: a grade 7 student (narrative) and a grade 4
// student marked ready to write (fable). Bede's opening turn carries the
// Essay Studio card (the stub's tool call); the child opens it, writes and
// finishes; the parent edits one rating, accepts (double clicked), and sees
// it in the Decided record and in the real writing summary.
const ESSAY_TEXT = 'We missed the bus that morning and walked the long way to school. ' +
  'On the way we found a lost dog and took it home to its owner.\n\nIt made us late, but the owner thanked us.';
const essayWriters = () => Object.entries(F.essayists || {});
async function noHorizontalScrollOn(pg) { return pg.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1); }
// What sticks out past the right edge, for the failure note: the elements
// reaching furthest right in PAGE coordinates (a page WebKit has already
// scrolled sideways reports viewport rects that all fit, so the viewport alone
// names nothing), plus the scroll offset and any element wider inside than out.
async function overflowNote(pg) {
  return pg.evaluate(() => {
    const vw = window.innerWidth, sx = window.scrollX;
    const all = [...document.querySelectorAll('body *')].map(e => ({ e, r: e.getBoundingClientRect() })).filter(({ r }) => r.width > 0);
    const name = e => `${e.tagName.toLowerCase()}${e.dataset.testid ? '[' + e.dataset.testid + ']' : ''}.${String(e.className).slice(0, 60)}`;
    const far = all.map(x => ({ ...x, right: x.r.right + sx })).sort((a, b) => b.right - a.right).slice(0, 4)
      .map(({ e, r, right }) => `${name(e)} right=${Math.round(right)} w=${Math.round(r.width)} pos=${getComputedStyle(e).position}`);
    const inner = all.filter(({ e }) => e.scrollWidth > e.clientWidth + 1 && e.clientWidth > 0 && getComputedStyle(e).overflowX === 'visible')
      .sort((a, b) => b.e.scrollWidth - a.e.scrollWidth).slice(0, 3).map(({ e }) => `${name(e)} scroll=${e.scrollWidth} client=${e.clientWidth}`);
    // Text that runs past the edge while its own box fits (a long word, a
    // select's label): measured by range, since an element's rect misses it.
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const text = []; const range = document.createRange();
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      if (!n.textContent.trim()) continue; range.selectNodeContents(n);
      const r = range.getBoundingClientRect();
      if (r.right + sx > vw + 1) text.push({ right: Math.round(r.right + sx), parent: name(n.parentElement), t: n.textContent.trim().slice(0, 40) });
    }
    text.sort((a, b) => b.right - a.right);
    const words = text.slice(0, 4).map(x => `${x.parent} right=${x.right} "${x.t}"`);
    // The path down to what carries the width: at each level the child whose
    // own extent reaches furthest right, zero-width boxes included.
    const chain = []; let at = document.body;
    for (let d = 0; d < 40 && at; d++) {
      let best = null, bestRight = vw + 1;
      for (const k of at.children) { const r = k.getBoundingClientRect(); const ext = r.left + sx + Math.max(k.scrollWidth, r.width); if (ext > bestRight) { best = k; bestRight = ext; } }
      if (!best) break; chain.push(`${best.tagName.toLowerCase()}.${String(best.className).slice(0, 30)}(${Math.round(bestRight)})`); at = best;
    }
    return `chain: ${chain.slice(-5).join(' > ')} ## viewport=${vw} clientWidth=${document.documentElement.clientWidth} scrollX=${Math.round(sx)} scrollWidth=${document.documentElement.scrollWidth} text: ${words.join(' | ')} inner: ${inner.join(' | ')} far: ${far.join(' | ')}`;
  });
}
// The whole note, and the page as the browser drew it, kept beside the run:
// a check's note is cut to fit the summary.
async function recordOverflow(pg, who) {
  const note = await overflowNote(pg);
  fs.writeFileSync(path.join(OUT, `overflow-${who}.log`), note + '\n');
  await pg.screenshot({ path: path.join(OUT, `overflow-${who}.png`), fullPage: true }).catch(() => {});
  return note;
}

async function essayChild(br, who, name, grade, ctxOpts) {
  const ctx = await br.newContext(ctxOpts); const c = await ctx.newPage(); c.on('dialog', d => d.accept());
  const pin = F.essayists[name].pin;
  try {
    await step(who, 'essay_sign_in', async () => {
      await c.goto(F.ui + '/?returnTo=' + encodeURIComponent('/session?student=' + name));
      await c.getByRole('button', { name: /Student/ }).first().click();
      const nm = c.getByPlaceholder('Emma'); if (await nm.count()) await nm.fill(name);
      await c.getByPlaceholder('Enter PIN').fill(pin);
      await c.getByRole('button', { name: /Continue/ }).click(); await c.waitForURL(/session/, { timeout: 30000 });
      await passIntro(c);
    });
    const start = c.getByRole('button', { name: 'Start an essay' });
    const offered = await start.waitFor({ timeout: 90000 }).then(() => true).catch(() => false);
    check(who, 'essay_card_offered', offered);
    // The student's own way in, beside Bede's card (owner direction 2026-11-29).
    const entry = c.getByTestId('essay-entry').getByRole('button', { name: 'Essay Studio' });
    check(who, 'essay_entry_shown', await entry.isVisible().catch(() => false));
    await step(who, 'essay_open', async () => { await start.click(); await c.getByRole('dialog', { name: 'Essay Studio' }).waitFor({ timeout: 30000 }); });
    const studio = c.getByRole('dialog', { name: 'Essay Studio' });
    const childFits = await noHorizontalScrollOn(c);
    check(who, 'essay_no_horizontal_scroll', childFits, childFits ? '' : await recordOverflow(c, who));
    await step(who, 'essay_get_ready', async () => {
      await studio.getByLabel('Which passage?').fill('Our reading book, chapter two');
      if (grade === '4') await studio.getByRole('button', { name: "I've read it" }).click();
      await studio.getByTestId('essay-model-panel').locator('textarea').first().fill('The writer tells what happened in order.');
      await studio.getByRole('button', { name: 'Start writing' }).click();
    });
    await step(who, 'essay_write', async () => {
      const box = studio.getByLabel('Your essay'); await box.waitFor({ timeout: 15000 });
      await c.waitForFunction(() => { const t = document.querySelector('[data-testid="essay-draft-panel"] textarea'); return t && !t.readOnly && !t.disabled; }, null, { timeout: 15000 });
      await box.fill(ESSAY_TEXT);
    });
    await step(who, 'essay_coaching', async () => {
      const ask = studio.getByRole('button', { name: 'Ask Bede to read it' });
      if (!(await ask.isVisible())) await studio.getByRole('button', { name: "Bede's note" }).click();
      await askForEssayNote(studio, ask);
    });
    check(who, 'essay_coaching_shown', /What happens next/.test(await studio.getByTestId('essay-coaching').innerText().catch(() => '')));
    await step(who, 'essay_finish', async () => {
      await studio.getByRole('button', { name: "I'm ready to check it" }).click();
      await studio.getByLabel('What did you notice?').fill('I put the dog part in the middle.');
      await studio.getByRole('button', { name: 'My essay is done' }).click();
      await studio.getByText('You finished this essay. You can still read it here.').first().waitFor({ timeout: 60000 });
    });
    check(who, 'essay_finished', true);
    const seen = await apiCall(c, `/essay-studio/${encodeURIComponent(name)}/proposals`);
    check(who, 'essay_child_cannot_read_the_reading', seen.status === 403, `GET proposals as the child -> ${seen.status}`);
  } catch (e) { check(who, 'journey_completed', false, e.message); await c.screenshot({ path: path.join(OUT, `fail-${who}.png`), fullPage: true }).catch(() => {}); }
  await ctx.close();
}

async function essayParent(br, who, name, ctxOpts) {
  const ctx = await br.newContext(ctxOpts); const p = await ctx.newPage(); p.on('dialog', d => d.accept());
  try {
    await step(who, 'essay_parent_sign_in', () => parentLogin(p));
    // Progress lists the students this tab has saved in Setup, so the parent
    // opens Setup and saves first, as the Practice Coach journey does (a fresh
    // device going straight to Progress shows "No students configured yet").
    await step(who, 'essay_parent_open_setup_and_save', async () => {
      await p.goto(F.ui + '/setup'); await p.getByText(name).first().waitFor({ timeout: 30000 });
      // The parent's acknowledgement that Bede supports their role, by its own words.
      const r = await saveSetup(p, who, () =>
        tick(p, who, p.getByRole('checkbox', { name: /I understand that Bede is an AI assistant/ }), 'hitl'));
      if (!r || ![200, 201, 204].includes(r.status())) {
        await p.screenshot({ path: path.join(OUT, `fail-${who}-setup.png`), fullPage: true }).catch(() => {});
        throw new Error(`POST /pod/configs -> ${r ? r.status() : 'never sent'}`);
      }
      await p.waitForURL(/pod|session/, { timeout: 30000 });
    });
    await p.goto(F.ui + '/progress?student=' + encodeURIComponent(name));
    const card = p.getByTestId('essay-proposal');
    const pending = await card.waitFor({ timeout: 90000 }).then(() => true).catch(() => false);
    check(who, 'essay_reading_waits_for_the_parent', pending);
    const parentFits = await noHorizontalScrollOn(p);
    check(who, 'essay_parent_no_horizontal_scroll', parentFits, parentFits ? '' : await recordOverflow(p, who));
    await step(who, 'essay_edit_and_accept', async () => {
      await card.getByLabel('Detail').selectOption('not_yet');
      await card.getByRole('button', { name: 'Accept with my changes' }).dblclick();
      await p.getByTestId('essay-decided-entry').first().waitFor({ state: 'attached', timeout: 60000 });
    });
    const listed = JSON.parse((await apiCall(p, `/essay-studio/${encodeURIComponent(name)}/proposals`)).body).proposals || [];
    const decided = listed.filter(x => x.status !== 'pending');
    check(who, 'essay_double_click_decides_once', listed.length === 1 && decided.length === 1 && decided[0].status === 'edited',
      JSON.stringify(listed.map(x => x.status)));
    await p.getByText(/^Decided \(/).click().catch(() => {});
    const record = await p.getByTestId('essay-decided-entry').first().innerText().catch(() => '');
    check(who, 'essay_decided_record_shows_the_change', /Detail: Bede suggested Secure, you chose Not yet/.test(record) && /Counted as that day/.test(record),
      record.replace(/\s+/g, ' ').slice(0, 200));
    const summary = await apiCall(p, `/diagnostic/${encodeURIComponent(name)}/summary?subject_area=composition`);
    const doms = summary.status === 200 ? JSON.parse(summary.body).domains : [];
    const detail = doms.find(d => d.skills[0].skill_id === 'composition.detail');
    check(who, 'essay_edited_rating_reached_the_writing_record', summary.status === 200 && detail && detail.level === 'gap',
      `summary ${summary.status} detail=${detail && detail.level}`);
    check(who, 'essay_no_rating_number_on_screen', !/\b4\.5\b/.test(await p.locator('body').innerText()));
  } catch (e) { check(who, 'journey_completed', false, e.message); await p.screenshot({ path: path.join(OUT, `fail-${who}.png`), fullPage: true }).catch(() => {}); }
  await ctx.close();
}

// ── The full writing journey: one writer, from not ready to a decided essay ─
// One grade 4 writer (run_journeys.py ENRICHMENT_WRITER), seeded NOT ready to
// write, runs the whole loop on the first browser or device:
//   1. not yet ready: no card and no entry, the server agrees;
//   2. the parent marks them ready in Setup;
//   3. the child opens the card, meets the model-first and tell-back-first
//      locks (on screen and on the server), reads, tells the fable back,
//      writes, saves and closes, reloads, comes back through the entry with
//      their words intact, asks Bede for a note that writes nothing into the
//      essay, revises, checks, reflects and finishes;
//   4. the parent accepts Bede's reading, sees it in the Decided record, in
//      the writing record (evidence_count) and in where the child is
//      working, then archives the essay and restores it.
// Each student's collapsed Setup panel holding the Essay Studio settings.
const CONTEXT_TOGGLE = /Session context \(optional\)/;
const STORY_FIRST = 'A small fox lived at the edge of the wood. Every morning she watched the farmer carry water past her den.';
const STORY_MORE = '\n\nOne dry summer the well ran low, and the fox showed the farmer a spring under the rocks.';
const STORY_REVISION = ' The farmer shared his bread with her after that.';
async function essaySignIn(c, name, pin) {
  await c.goto(F.ui + '/?returnTo=' + encodeURIComponent('/session?student=' + name));
  await c.getByRole('button', { name: /Student/ }).first().click();
  const nm = c.getByPlaceholder('Emma'); if (await nm.count()) await nm.fill(name);
  await c.getByPlaceholder('Enter PIN').fill(pin);
  await c.getByRole('button', { name: /Continue/ }).click(); await c.waitForURL(/session/, { timeout: 30000 });
  await passIntro(c);
}
async function parentSaveSetup(p, who, before) {
  await p.goto(F.ui + '/setup');
  await p.getByText(F.enrichment.name).first().waitFor({ timeout: 30000 });
  // After a reload the form shows the saved plan again, so `before` (the
  // change this parent came to make) runs on every attempt.
  const r = await saveSetup(p, who, async () => {
    if (before) await before();
    await tick(p, who, p.getByRole('checkbox', { name: /I understand that Bede is an AI assistant/ }), 'hitl');
  });
  if (!r || ![200, 201, 204].includes(r.status())) {
    await p.screenshot({ path: path.join(OUT, `fail-${who}-setup.png`), fullPage: true }).catch(() => {});
    throw new Error(`POST /pod/configs -> ${r ? r.status() : 'never sent'}`);
  }
  await p.waitForURL(/pod|session/, { timeout: 30000 });
}
async function essayEnrichment(br, tag, ctxOpts, otherSetupSaves = Promise.resolve()) {
  const { name, pin } = F.enrichment;
  const enc = encodeURIComponent(name);
  const who = `essay_enrichment${tag}`;
  const status = async (pg) => { const r = await apiCall(pg, `/essay-studio/${enc}/status?subject=language_arts`); return r.status === 200 ? JSON.parse(r.body) : { status: r.status }; };
  let ctx = await br.newContext(ctxOpts); let pg = await ctx.newPage(); pg.on('dialog', d => d.accept());
  try {
    // 1. Not yet ready to write.
    await step(who, 'enrichment_child_before_ready', async () => { await essaySignIn(pg, name, pin); await inputReady(pg); });
    const early = await status(pg);
    await pg.waitForTimeout(1500);
    const noCard = !(await pg.getByRole('button', { name: 'Start an essay' }).isVisible().catch(() => false));
    // Without the header button (older builds) there is no entry at all; with
    // it, the entry opens to the readiness sentence and offers no Start.
    let noEntry = (await pg.getByTestId('essay-entry').count()) === 0;
    if (!noEntry) {
      await pg.getByTestId('essay-entry').getByRole('button', { name: 'Essay Studio' }).click();
      const note = pg.getByTestId('essay-entry-not-ready');
      // waitFor, not isVisible: isVisible answers at once, before the
      // panel's status call has come back.
      noEntry = await note.waitFor({ timeout: 15000 }).then(() => true).catch(() => false) &&
        !(await pg.getByTestId('essay-entry-panel').getByRole('button', { name: 'Start an essay' }).isVisible().catch(() => false));
      await pg.getByTestId('essay-entry').getByRole('button', { name: 'Essay Studio' }).click();
    }
    check(who, 'enrichment_not_offered_before_ready', noCard && noEntry && early.available === false && early.narration_first === true,
      `card=${!noCard} entry=${!noEntry} status=${JSON.stringify(early).slice(0, 120)}`);
    await ctx.close();

    // 2. The parent marks the child ready, once no other parent can still
    // save. A Setup save sends the whole household from that tab's own copy
    // (POST /pod/configs upserts every student), so another slot's parent
    // whose Setup page loaded before this tick and saved after it wrote the
    // old "not ready" back: tick() waits up to 15 s for network idle first,
    // and a Chromium Setup page never goes idle, so that window was 15 s
    // wide. The child was then refused Essay Studio (no card, a card that
    // opened nothing, or no "Continue writing" after the reload).
    await otherSetupSaves;
    ctx = await br.newContext(ctxOpts); pg = await ctx.newPage(); pg.on('dialog', d => d.accept());
    await step(who, 'enrichment_parent_marks_ready', async () => {
      await parentLogin(pg);
      await parentSaveSetup(pg, who, async () => {
        // The checkbox sits in each student's collapsed "session context"
        // panel: open them one at a time until this writer's appears.
        const ready = pg.getByRole('checkbox', { name: `${name} is ready to write in Essay Studio` });
        const toggles = pg.getByRole('button', { name: CONTEXT_TOGGLE });
        for (let i = 0, n = await toggles.count(); i < n && !(await ready.count()); i++) await toggles.nth(i).click();
        await tick(pg, who, ready, 'essay_ready');
      });
    });
    const ready = await status(pg);
    check(who, 'enrichment_ready_after_the_parent_ticks', ready.available === true && ready.narration_first === false,
      JSON.stringify(ready).slice(0, 120));
    await ctx.close();

    // 3. The child writes, from the model to a finished essay.
    ctx = await br.newContext(ctxOpts); pg = await ctx.newPage(); pg.on('dialog', d => d.accept());
    const c = pg;
    await step(who, 'enrichment_child_sign_in', () => essaySignIn(c, name, pin));
    const start = c.getByRole('button', { name: 'Start an essay' });
    check(who, 'enrichment_card_offered', await start.waitFor({ timeout: 90000 }).then(() => true).catch(() => false));
    await step(who, 'enrichment_open', async () => { await start.click(); await c.getByRole('dialog', { name: 'Essay Studio' }).waitFor({ timeout: 30000 }); });
    const studio = c.getByRole('dialog', { name: 'Essay Studio' });
    const draftOf = async () => JSON.parse((await apiCall(c, `/essay-studio/${enc}/drafts/active`)).body);
    // Writing before the model is read is refused, on screen and on the server.
    await step(who, 'enrichment_try_to_write_first', async () => {
      await studio.getByLabel('Which passage?').fill('Our fables book, page twelve');
      await studio.getByRole('button', { name: 'Start writing' }).click();
      await studio.getByTestId('essay-write-lock').waitFor({ timeout: 15000 });
    });
    const lock1 = await studio.getByTestId('essay-write-lock').innerText().catch(() => '');
    let d0 = await draftOf();
    const early409 = await apiCall(c, `/essay-studio/${enc}/drafts/${d0.id}`, 'PUT', { version: d0.version, text: 'Too soon.' });
    check(who, 'enrichment_model_comes_first', /Read your model first/.test(lock1) && early409.status === 409 && /model_first/.test(early409.body),
      `lock="${lock1.slice(0, 60)}" put=${early409.status}`);
    // Reading the model is not enough for a fable: it is told back first.
    await step(who, 'enrichment_read_the_model', async () => {
      await studio.getByRole('button', { name: 'Read and plan' }).click();
      await studio.getByRole('button', { name: "I've read it" }).click();
      await studio.getByTestId('essay-model-read').waitFor({ timeout: 15000 });
      await studio.getByRole('button', { name: 'Start writing' }).click();
    });
    const lock2 = await studio.getByTestId('essay-write-lock').innerText().catch(() => '');
    d0 = await draftOf();
    const tell409 = await apiCall(c, `/essay-studio/${enc}/drafts/${d0.id}`, 'PUT', { version: d0.version, text: 'Too soon.' });
    check(who, 'enrichment_fable_told_back_first', /Tell the fable you read back/.test(lock2) && tell409.status === 409 && /tell_back_first/.test(tell409.body),
      `lock="${lock2.slice(0, 60)}" put=${tell409.status}`);
    await step(who, 'enrichment_tell_back_and_write', async () => {
      await studio.getByRole('button', { name: 'Read and plan' }).click();
      await studio.getByTestId('essay-model-panel').locator('textarea').first().fill('A fox could not reach the grapes, so she said they were sour anyway.');
      await studio.getByRole('button', { name: 'Start writing' }).click();
      const box = studio.getByLabel('Your essay');
      await c.waitForFunction(() => { const t = document.querySelector('[data-testid="essay-draft-panel"] textarea'); return t && !t.readOnly && !t.disabled; }, null, { timeout: 15000 });
      await box.fill(STORY_FIRST);
      await studio.getByTestId('essay-save-status').filter({ hasText: 'Saved' }).waitFor({ timeout: 30000 });
      await studio.getByRole('button', { name: 'Save and close' }).click();
      await studio.waitFor({ state: 'detached', timeout: 30000 });
    });
    // Coming back: reload the lesson and continue through the student's own entry.
    await step(who, 'enrichment_come_back', async () => {
      await c.reload(); await passIntro(c);
      // A reload starts a fresh session at the plan's first subject, which
      // for this writer is Language Arts, where the entry lives.
      await c.getByTestId('essay-entry').getByRole('button', { name: 'Essay Studio' }).click({ timeout: 60000 });
      await c.getByTestId('essay-entry-panel').getByRole('button', { name: 'Continue writing' }).click();
      await c.getByRole('dialog', { name: 'Essay Studio' }).waitFor({ timeout: 30000 });
    });
    const box = studio.getByLabel('Your essay');
    const resumed = await box.inputValue().catch(() => '');
    check(who, 'enrichment_words_kept_across_a_reload', resumed === STORY_FIRST, `got ${JSON.stringify(resumed.slice(0, 60))}`);
    await step(who, 'enrichment_ask_for_a_note', async () => {
      if (!(await box.isVisible())) await studio.getByRole('button', { name: 'Write it' }).click();
      const ask = studio.getByRole('button', { name: 'Ask Bede to read it' });
      if (!(await ask.isVisible())) await studio.getByRole('button', { name: "Bede's note" }).click();
      // The safety check failing on purpose first: persistent, then a deliberate retry.
      await essayCheckFailures(who, studio, box, ask, STORY_FIRST + STORY_MORE);
      if (!(await box.isVisible())) await studio.getByRole('button', { name: 'My essay' }).click();
      await box.fill(STORY_FIRST + STORY_MORE);
      await studio.getByTestId('essay-save-status').filter({ hasText: 'Saved' }).waitFor({ timeout: 30000 });
      if (!(await ask.isVisible())) await studio.getByRole('button', { name: "Bede's note" }).click();
      await askForEssayNote(studio, ask);
    });
    const note = await studio.getByTestId('essay-coaching').innerText().catch(() => '');
    const afterNote = (await draftOf()).text;
    const onScreen = await box.inputValue().catch(() => '');
    const written = STORY_FIRST + STORY_MORE;
    check(who, 'enrichment_note_writes_nothing_into_the_essay', /\?/.test(note) && afterNote === written && onScreen === written,
      `note=${JSON.stringify(note.slice(0, 80))} saved_changed=${afterNote !== written} screen_changed=${onScreen !== written} saved_end=${JSON.stringify(afterNote.slice(-60))}`);
    await step(who, 'enrichment_revise_and_finish', async () => {
      if (!(await box.isVisible())) await studio.getByRole('button', { name: 'My essay' }).click();
      await box.fill(STORY_FIRST + STORY_MORE + STORY_REVISION);
      await studio.getByTestId('essay-save-status').filter({ hasText: 'Saved' }).waitFor({ timeout: 30000 });
      await studio.getByRole('button', { name: "I'm ready to check it" }).click();
      await studio.getByLabel('What did you notice?').fill('I added what the farmer did at the end.');
      await studio.getByRole('button', { name: 'My essay is done' }).click();
      await studio.getByText('You finished this essay. You can still read it here.').first().waitFor({ timeout: 60000 });
    });
    const final = await apiCall(c, `/essay-studio/${enc}/drafts`);
    check(who, 'enrichment_child_cannot_list_or_read_the_reading', final.status === 403 &&
      (await apiCall(c, `/essay-studio/${enc}/proposals`)).status === 403, `list=${final.status}`);
    const fits = await noHorizontalScrollOn(c);
    check(who, 'enrichment_child_no_horizontal_scroll', fits, fits ? '' : await recordOverflow(c, who));
    await ctx.close();

    // 4. The parent decides, and the decision reaches the record.
    ctx = await br.newContext(ctxOpts); pg = await ctx.newPage(); pg.on('dialog', d => d.accept());
    const p = pg;
    await step(who, 'enrichment_parent_opens_progress', async () => {
      await parentLogin(p); await parentSaveSetup(p, who);
      await p.goto(F.ui + '/progress?student=' + enc);
      await p.getByTestId('essay-proposal').waitFor({ timeout: 90000 });
    });
    const summaryCount = async () => { const r = await apiCall(p, `/diagnostic/${enc}/summary?subject_area=composition`); if (r.status === 404) return 0; return r.status === 200 ? JSON.parse(r.body).evidence_count : -r.status; };
    const before = await summaryCount();
    const words = await p.getByTestId('essay-proposal').innerText().catch(() => '');
    check(who, 'enrichment_reading_shows_the_childs_revised_words', words.includes('The farmer shared his bread'), words.replace(/\s+/g, ' ').slice(0, 120));
    await step(who, 'enrichment_parent_accepts', async () => {
      await p.getByTestId('essay-proposal').getByRole('button', { name: 'Accept', exact: true }).click();
      await p.getByTestId('essay-decided-entry').first().waitFor({ state: 'attached', timeout: 60000 });
    });
    const after = await summaryCount();
    await p.getByText(/^Decided \(/).click().catch(() => {});
    const record = await p.getByTestId('essay-decided-entry').first().innerText().catch(() => '');
    check(who, 'enrichment_accepted_reading_counts', after === before + 1 && /Counted as that day/.test(record),
      `evidence ${before} -> ${after}; counted=${/Counted as that day/.test(record)}; record=${record.replace(/\s+/g, ' ').slice(0, 100)}`);
    const support = await p.getByTestId('essay-support').innerText().catch(() => '');
    check(who, 'enrichment_shows_where_the_child_is_working', /working here now/.test(support), support.replace(/\s+/g, ' ').slice(0, 120));
    await step(who, 'enrichment_archive_and_restore', async () => {
      const row = p.getByTestId('essay-parent-card').getByTestId('essay-parent-row').first();
      await row.getByRole('button', { name: 'Archive' }).click();
      const shelf = p.getByTestId('essay-archived'); await shelf.waitFor({ timeout: 30000 });
      await shelf.locator('summary').click();
      await shelf.getByRole('button', { name: 'Restore' }).click();
      await shelf.waitFor({ state: 'detached', timeout: 30000 });
    });
    const listed = JSON.parse((await apiCall(p, `/essay-studio/${enc}/drafts`)).body).drafts || [];
    check(who, 'enrichment_archive_then_restore_keeps_the_essay', listed.length === 1 && listed[0].status === 'finished' && listed[0].word_count > 30,
      JSON.stringify(listed.map(x => [x.status, x.word_count])));
    const pfits = await noHorizontalScrollOn(p);
    check(who, 'enrichment_parent_no_horizontal_scroll', pfits, pfits ? '' : await recordOverflow(p, who));
  } catch (e) { check(who, 'journey_completed', false, e.message); await pg.screenshot({ path: path.join(OUT, `fail-${who}.png`), fullPage: true }).catch(() => {}); }
  await ctx.close().catch(() => {});
}
const ENRICHMENT_CHECKS = ['enrichment_not_offered_before_ready', 'enrichment_ready_after_the_parent_ticks', 'enrichment_card_offered',
  'enrichment_model_comes_first', 'enrichment_fable_told_back_first', 'enrichment_words_kept_across_a_reload',
  'essay_persistent_check_failure_releases_nothing', 'essay_deliberate_retry_is_checked_again',
  'enrichment_note_writes_nothing_into_the_essay', 'enrichment_child_cannot_list_or_read_the_reading', 'enrichment_child_no_horizontal_scroll',
  'enrichment_reading_shows_the_childs_revised_words', 'enrichment_accepted_reading_counts', 'enrichment_shows_where_the_child_is_working',
  'enrichment_archive_then_restore_keeps_the_essay', 'enrichment_parent_no_horizontal_scroll'];

async function essayJourneys(browsers) {
  if (!essayWriters().length) return;
  fs.writeFileSync(path.join(CTL, 'seed_essay'), String(now()));
  await waitFile('essay_seeded', 120000);
  const slots = PROFILE === 'mobile'
    ? F.devices.map((dev, i) => ({ br: browsers[F.browsers.indexOf(pw.devices[dev].defaultBrowserType)], tag: `${i + 1}_${dev.replace(/\s+/g, '_')}`, opts: { ...pw.devices[dev] } }))
    : F.browsers.map((b, i) => ({ br: browsers[i], tag: `${i + 1}_${b}`, opts: { viewport: { width: 1366, height: 900 } } }));
  // Each slot's writer journeys end with its parent's only Setup save; the
  // full writing journey changes a setting with one of its own, so it waits
  // for every other slot's saves first (see essayEnrichment, step 2).
  const writers = slots.map((slot, i) => (async () => {
    for (const [name, w] of essayWriters().filter(([, w]) => w.slot === i)) {
      await essayChild(slot.br, `essay_child${slot.tag}_g${w.grade}`, name, w.grade, slot.opts);
      await essayParent(slot.br, `essay_parent${slot.tag}_g${w.grade}`, name, slot.opts);
    }
  })());
  const otherSetupSaves = Promise.all(writers.slice(1).map(w => w.catch(() => {})));
  await Promise.all(slots.map(async (slot, i) => {
    await writers[i];
    if (i === 0 && F.enrichment) await essayEnrichment(slot.br, slot.tag, slot.opts, otherSetupSaves);
  }));
}

function essayExpectedChecks() {
  const tags = PROFILE === 'mobile' ? F.devices.map((dev, i) => `${i + 1}_${dev.replace(/\s+/g, '_')}`) : F.browsers.map((b, i) => `${i + 1}_${b}`);
  const out = [];
  tags.forEach((tag, i) => {
    for (const [, w] of essayWriters().filter(([, w]) => w.slot === i)) {
      for (const c of ['essay_card_offered', 'essay_entry_shown', 'essay_no_horizontal_scroll', 'essay_coaching_shown', 'essay_finished', 'essay_child_cannot_read_the_reading'])
        out.push([`essay_child${tag}_g${w.grade}`, c]);
      for (const c of ['essay_reading_waits_for_the_parent', 'essay_parent_no_horizontal_scroll', 'essay_double_click_decides_once',
        'essay_decided_record_shows_the_change', 'essay_edited_rating_reached_the_writing_record', 'essay_no_rating_number_on_screen'])
        out.push([`essay_parent${tag}_g${w.grade}`, c]);
    }
  });
  if (F.enrichment && tags.length) for (const c of ENRICHMENT_CHECKS) out.push([`essay_enrichment${tags[0]}`, c]);
  return out;
}

// Every check a complete run must produce. A journey that stops early writes
// fewer checks than it should, and a check that never ran is not a pass: the
// run fails if any of these is missing, not only if one recorded ok=false.
function expectedChecks() {
  const out = [];
  if (PROFILE === 'boundary') {
    F.browsers.forEach((b, i) => {
      for (const c of ['open_redirect_refused', 'wrong_password_plain_error', 'invalid_token_logs_out_with_notice', 'back_after_logout_shows_no_household',
        'oversize_upload_refused_before_send', 'unsupported_upload_refused_without_reading', 'double_approve_single_set']) out.push([`parent${i + 1}_${b}`, c]);
      for (const c of ['blank_message_not_sent', 'overlong_message_handled_plainly', 'child_cannot_open_parent_pages', 'text_scale_200_no_horizontal_scroll',
        'conversation_visible_at_200']) out.push([`child${i + 1}_${b}`, c]);
    });
    for (const c of ['parent_locked_after_repeated_failures', 'locked_parent_refused_even_with_right_password', 'recovery_reachable_while_locked']) out.push(['lockout', c]);
    return out;
  }
  if (PROFILE === 'mobile') {
    F.devices.forEach((dev, i) => {
      const d = dev.replace(/\s+/g, '_');
      for (const c of ['setup_no_horizontal_scroll', 'overlapping_pod_save_ok', 'progress_no_horizontal_scroll', 'planning_blocked_while_flagged',
        'approved_set_saved_for_the_right_learner', 'logged_out_no_stale_content']) out.push([`parent${i + 1}_${d}`, c]);
      for (const c of ['session_no_horizontal_scroll', 'answer_box_visible_after_reply']) out.push([`child${i + 1}_${d}`, c]);
    });
    return out.concat(essayExpectedChecks());
  }
  F.browsers.forEach((b, i) => {
    for (const c of ['overlapping_pod_save_ok', 'planning_blocked_while_flagged', 'approved_set_saved_for_the_right_learner',
      'approved_set_persisted_after_restart', 'child_answer_visible_to_parent_after_restart']) out.push([`parent${i + 1}_${b}`, c]);
    const child = [];
    if (i === 0) child.push('client_retry_recovers_dropped_connection', 'midstream_restart_shows_plain_message');
    if (i === 1) child.push('no_service_worker_in_control', 'turn_survives_network_blip');
    if (N > 1) child.push('sibling_data_refused');
    child.push('answer_persisted_after_restart', 'answer_retry_is_idempotent');
    for (const c of child) out.push([`child${i + 1}_${b}`, c]);
  });
  return out.concat(essayExpectedChecks());
}

function pct(a, q) { const s = [...a].sort((x, y) => x - y); return s.length ? s[Math.min(s.length - 1, Math.ceil(q * s.length) - 1)] : null; }

(async () => {
  const browsers = [];
  for (const b of F.browsers) {
    const br = await launch(b); browsers.push(br);
    console.log(`browser ${b}: ${br.browserType().name()} ${br.version()}`);
  }
  if (PROFILE === 'mobile') {
    // Each emulated device runs on the engine its descriptor names (WebKit
    // for iPhone/iPad, Chromium for Android), never on a substitute.
    const engineOf = dev => pw.devices[dev].defaultBrowserType;
    const brFor = dev => { const k = F.browsers.indexOf(engineOf(dev)); if (k < 0) throw new Error(`no ${engineOf(dev)} browser launched for ${dev}`); return browsers[k]; };
    await Promise.all(F.devices.flatMap((dev, i) => [mobileParent(brFor(dev), dev, i), mobileChild(brFor(dev), dev, i)]));
    await essayJourneys(browsers);
  } else if (PROFILE === 'boundary') {
    await Promise.all(F.browsers.flatMap((b, i) => [boundaryParent(browsers[i], b, i), boundaryChild(browsers[i], b, i)]));
    await boundaryLockout(browsers[0]);
  } else {
    await Promise.all(F.browsers.flatMap((b, i) => [parent(browsers[i], b, i), child(browsers[i], b, i)]));
    await essayJourneys(browsers);
  }
  const versions = Object.fromEntries(F.browsers.map((b, i) => [b, `${browsers[i].browserType().name()} ${browsers[i].version()}`]));
  for (const br of browsers) await br.close();
  const have = new Set(checks.map(c => `${c.user}|${c.check}`));
  const missing = expectedChecks().filter(([u, c]) => !have.has(`${u}|${c}`)).map(([u, c]) => `${u}/${c}`);
  for (const m of missing) console.log(`MISSING ${m}`);
  const byStep = {};
  for (const s of steps.filter(s => s.ok)) (byStep[s.step] ||= []).push(s.ms);
  const latency = Object.fromEntries(Object.entries(byStep).map(([k, v]) => [k, { n: v.length, p50: pct(v, 0.5), p95: pct(v, 0.95), max: Math.max(...v) }]));
  const summary = { sha: F.sha, os: F.os, os_detail: F.os_detail, profile: PROFILE, evidence: PROFILE === 'mobile' ? 'emulated' : PROFILE === 'boundary' ? 'boundary' : 'desktop-browser',
    devices: PROFILE === 'mobile' ? F.devices : undefined, playwright: require('playwright/package.json').version,
    browsers: versions, users: 2 * N, checks: checks.length, failed_checks: checks.filter(c => !c.ok).length,
    expected_checks: expectedChecks().length, missing_checks: missing,
    steps: steps.length, failed_steps: steps.filter(s => !s.ok).length, latency_ms: latency };
  fs.writeFileSync(path.join(OUT, 'results.json'), JSON.stringify({ summary, checks, steps }, null, 1));
  console.log('SUMMARY ' + JSON.stringify(summary));
  process.exit(summary.failed_checks || summary.failed_steps || missing.length ? 1 : 0);
})();
