// The child-device steps shared by the browser journeys (journeys.cjs) and the
// capacity run (../capacity/browser_sessions.cjs), so both drive the app the
// same way. F needs `ui` (the app's address) and `learners` (name -> PIN).
// Sample data only.
module.exports = function childSteps(F) {
  const replies = c => c.evaluate(() => (document.body.innerText.match(/STUB-TUTOR/g) || []).length);
  const inputReady = c => c.waitForFunction(() => { const t = [...document.querySelectorAll('textarea')].pop(); return t && !t.disabled; }, null, { timeout: 60000 });
  // Returns how long the reply took: first_ms when Bede's first words appear
  // (the stub's first chunk carries the STUB-TUTOR marker), done_ms when the
  // answer box is usable again. The journeys ignore it; the capacity run
  // records it.
  async function sendChat(c, text) {
    const n = await replies(c); await inputReady(c);
    const ta = c.locator('textarea').last(); await ta.fill(text);
    const t0 = Date.now(); await ta.press('Enter');
    await c.waitForFunction(n => (document.body.innerText.match(/STUB-TUTOR/g) || []).length >= n, n + 1, { timeout: 90000 });
    const first_ms = Date.now() - t0;
    await inputReady(c);
    return { first_ms, done_ms: Date.now() - t0 };
  }
  // The one-time "Meet Bede" introduction can take several seconds to render
  // on a slow runner. Wait for either its button or Bede's first message
  // rather than giving up after a fixed few seconds.
  async function passIntro(c) {
    const go = c.getByRole('button', { name: "Let's begin!" });
    for (let i = 0; i < 150; i++) {
      if (await go.isVisible().catch(() => false)) { await go.click(); return; }
      if (await c.evaluate(() => /STUB-TUTOR/.test(document.body.innerText)).catch(() => false)) return;
      await c.waitForTimeout(200);
    }
  }
  // DIAGNOSTIC ONLY, never for main: what the first sign-in click waits for.
  // The trace stops before any PIN, password or token exists.
  const os = require('os'), path = require('path');
  const seen = new Set(), t00 = Date.now();
  let prev = os.cpus();
  if (F.profile === 'boundary') {
    console.log(`DIAG host cpu="${os.cpus()[0].model}" cores=${os.cpus().length} mem_gb=${(os.totalmem() / 2 ** 30).toFixed(1)}`);
    setInterval(() => {
      const cur = os.cpus(); let idle = 0, all = 0, steal = 0;
      cur.forEach((k, i) => { for (const m of Object.keys(k.times)) { const d = k.times[m] - prev[i].times[m]; all += d; if (m === 'idle') idle += d; } });
      prev = cur;
      try { steal = Number(require('fs').readFileSync('/proc/stat', 'utf8').split('\n')[0].trim().split(/\s+/)[8]); } catch {}
      console.log(`DIAG load t=${Date.now() - t00} busy_pct=${Math.round(100 * (1 - idle / all))} load1=${os.loadavg()[0].toFixed(1)} steal_ticks=${steal} free_gb=${(os.freemem() / 2 ** 30).toFixed(1)}`);
    }, 2000).unref();
  }
  async function diagnosed(c, name, fn) {
    if (F.profile !== 'boundary' || seen.has(name)) return fn(() => {});
    seen.add(name);
    const ctx = c.context(), engine = ctx.browser().browserType().name(), t0 = Date.now(), marks = {}, reqs = [];
    const tag = `${engine}-${seen.size}`;
    c.on('requestfinished', r => { if (!marks.click_done) reqs.push([new URL(r.url()).pathname, r.timing().startTime ? Math.round(r.timing().startTime - t0) : null, Math.round(r.timing().responseEnd)]); });
    await c.addInitScript(() => {
      const d = window.__diag = { frames: [], ticks: [] };
      const f = () => { d.frames.push(Math.round(performance.now())); requestAnimationFrame(f); }; requestAnimationFrame(f);
      setInterval(() => d.ticks.push(Math.round(performance.now())), 100);
    });
    await ctx.tracing.start({ screenshots: true, snapshots: true });
    let err;
    try { await fn(k => { marks[k] = Date.now() - t0; }); } catch (e) { err = e; marks.failed = Date.now() - t0; console.log(`DIAG ${tag} error ${e.message}`); }
    const state = await Promise.race([c.evaluate(() => {
      const gaps = a => { let m = 0; for (let i = 1; i < a.length; i++) m = Math.max(m, a[i] - a[i - 1]); return m; };
      const n = performance.getEntriesByType('navigation')[0] || {}, d = window.__diag || { frames: [], ticks: [] };
      const b = [...document.querySelectorAll('button')].find(x => /Student/.test(x.textContent)), r = b && b.getBoundingClientRect();
      const top = r && document.elementFromPoint(r.x + r.width / 2, r.y + r.height / 2);
      return { visibility: document.visibilityState, now: Math.round(performance.now()), dcl: Math.round(n.domContentLoadedEventEnd), load: Math.round(n.loadEventEnd),
        frames: d.frames.length, first_frame: d.frames[0], longest_frame_gap: gaps(d.frames), ticks: d.ticks.length, longest_tick_gap: gaps(d.ticks),
        button: b && { disabled: b.disabled, rect: [r.x, r.y, r.width, r.height].map(Math.round), covered_by: top && !b.contains(top) ? top.tagName + '.' + top.className : null } };
    }).catch(e => ({ evaluate_error: String(e).slice(0, 160) })), new Promise(r => setTimeout(() => r({ evaluate_error: 'no answer in 10 s' }), 10000))]);
    console.log(`DIAG ${tag} t0=${t0 - t00} marks=${JSON.stringify(marks)} state=${JSON.stringify(state)}`);
    console.log(`DIAG ${tag} requests=${JSON.stringify(reqs)}`);
    // The action log and events as JSON (the workflow uploads *.json); pictures and page snapshots are left out.
    const zip = path.join(F.out, `signin-${tag}.trace.zip`);
    await ctx.tracing.stop({ path: zip }).then(() => {
      const text = require('child_process').execFileSync('unzip', ['-p', zip, '*trace.trace'], { maxBuffer: 2 ** 28, encoding: 'utf8' });
      const events = text.split('\n').filter(Boolean).map(l => JSON.parse(l)).filter(e => e.type !== 'frame-snapshot');
      require('fs').writeFileSync(path.join(F.out, `signin-trace-${tag}.json`), JSON.stringify(events));
      for (const e of events) if (e.type === 'log') console.log(`DIAG ${tag} log t=${Math.round(e.time)} ${e.message}`);
    }).catch(e => console.log(`DIAG ${tag} trace ${e.message}`));
    if (err) throw err;
  }
  async function childLogin(c, name) {
    await diagnosed(c, name, async (mark) => {
      await c.goto(F.ui + '/?returnTo=' + encodeURIComponent('/session?student=' + name)); mark('goto_done');
      const b = c.getByRole('button', { name: /Student/ }).first();
      await b.waitFor({ state: 'visible' }); mark('button_visible');
      await b.click(); mark('click_done');
    });
    const nm = c.getByPlaceholder('Emma'); if (await nm.count()) await nm.fill(name);
    await c.getByPlaceholder('Enter PIN').fill(F.learners[name]);
    await c.getByRole('button', { name: /Continue/ }).click(); await c.waitForURL(/session/, { timeout: 30000 });
    await passIntro(c);
    await c.waitForFunction(() => /STUB-TUTOR/.test(document.body.innerText), null, { timeout: 60000 });
  }
  // After a reload, is this child still in the lesson or back at sign-in? The
  // login page's own URL carries ?returnTo=%2Fsession…, so test the PATH, and
  // wait for one of the two screens to render before deciding.
  async function stillInLesson(c) {
    await c.waitForFunction(() => document.querySelector('textarea') || document.querySelector('input[placeholder="Enter PIN"]') ||
      [...document.querySelectorAll('button')].some(b => /Student|Let's begin!/.test(b.textContent)), null, { timeout: 30000 }).catch(() => {});
    return new URL(c.url()).pathname.startsWith('/session') && !(await c.getByPlaceholder('Enter PIN').count());
  }
  return { replies, inputReady, sendChat, passIntro, childLogin, stillInLesson };
};
