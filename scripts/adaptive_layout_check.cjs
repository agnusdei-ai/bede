// Adaptive layout check: the setup wizard and the app's screens across phone,
// tablet, laptop and desktop sizes. Run by hand (jsdom does no layout).
//
//   # the app, every API call mocked:
//   (cd homeschool-tutor && npx vite --port 5301 --host 127.0.0.1)
//   APP_URL=http://127.0.0.1:5301 node scripts/adaptive_layout_check.cjs
//
// The wizard pages are rendered by scripts/setup_wizard/wizard.py's own
// render functions (python3 is called), so no wizard server is needed.
//
// Options (environment): ONLY=wizard|app, VPS=375x812,..., SCALES=100,200,
// ZOOM=1 (adds browser zoom 200% at 1366x768), OUT=<file.json>,
// PLAYWRIGHT_PATH=<path to playwright-core> if `playwright` is not on the
// module path (e.g. /opt/node-tools/node_modules/playwright-core).
//
// Fails (exit 1) on what a person cannot get past: the page scrolling
// sideways, a control outside the screen that nothing scrolls to, a control
// covered by another one, a dialog taller than the screen that does not
// scroll. Small tap targets, clipped text and over-long prose lines are
// reported for review and do not fail the run.
const { chromium } = require(process.env.PLAYWRIGHT_PATH || 'playwright')
const { execFileSync } = require('child_process')
const fs = require('fs')
const os = require('os')
const path = require('path')

const ROOT = path.resolve(__dirname, '..')
const APP = process.env.APP_URL || 'http://127.0.0.1:5301'
const ONLY = process.env.ONLY || ''
const DEFAULT_VPS = '360x740,375x812,390x844,844x390,768x1024,820x1180,1180x820,1280x720,1366x768,1440x900,1920x1080,2560x1440'
const VPS = (process.env.VPS || DEFAULT_VPS).split(',').map((s) => s.split('x').map(Number))
const SCALES = (process.env.SCALES || '100,150,200').split(',').map(Number)
const TOUCH_MAX_WIDTH = 1180 // phones and tablets: checked for 44 px targets

const b64 = (o) => Buffer.from(JSON.stringify(o)).toString('base64url')
const token = (role) => `${b64({ alg: 'none' })}.${b64({ exp: Math.floor(Date.now() / 1000) + 3600, role })}.x`

const STUDENT = {
  student_name: 'Sample Learner One', grade: '3', grade_stage: '3-5',
  subjects: ['morning_time', 'mathematics', 'language_arts', 'living_books', 'history', 'nature_study', 'art_music', 'scripture'],
  session_cap_minutes: 120, companion_mode: 'full_plan', current_unit: 'Ancient Egypt and the Nile',
  lesson_focus: 'Narrating the story of Joseph in his own words', term_mastery_topics: ['Multiplication facts', 'Long vowels'],
}
const STUDENT2 = { ...STUDENT, student_name: 'Sample Learner Two', grade: 'K', grade_stage: 'K-2', subjects: ['morning_time', 'mathematics', 'language_arts'] }

// Render the wizard's real pages with its own functions.
function wizardPages() {
  const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'bede-wizard-'))
  const py = `
import sys; sys.path.insert(0, ${JSON.stringify(path.join(ROOT, 'scripts/setup_wizard'))})
import wizard as w
o = ${JSON.stringify(dir + '/')}
open(o+'consent.html','w').write(w.render_consent())
open(o+'form.html','w').write(w.render_form())
open(o+'form-error.html','w').write(w.render_form(error="The parent password must be at least 8 characters long and must not be a published example value from this repository's documentation."))
open(o+'success.html','w').write(w.render_success({'lan_hostname': 'bede-home.local'}))
open(o+'declined.html','w').write(w.render_declined())
`
  execFileSync('python3', ['-c', py], { stdio: 'inherit' })
  return fs.readdirSync(dir).map((f) => ({ name: 'wizard/' + f.replace('.html', ''), file: path.join(dir, f) }))
}

const APP_SCREENS = [
  { name: 'login', path: '/', role: null },
  { name: 'account-recovery', path: '/', role: null, click: 'Forgot' },
  { name: 'setup', path: '/setup', role: 'parent', expand: true },
  { name: 'pod', path: '/pod', role: 'parent' },
  { name: 'progress', path: '/progress', role: 'parent', expand: true },
  { name: 'sandbox', path: '/sandbox', role: 'parent' },
  { name: 'session', path: '/session', role: 'parent', config: STUDENT },
  // What opens from the lesson header: Essay Studio, the More menu, the subjects.
  { name: 'session-essay', path: '/session', role: 'parent', config: { ...STUDENT, grade: '7', grade_stage: '6-8' }, button: /^Essay/ },
  { name: 'session-more', path: '/session', role: 'parent', config: STUDENT, button: /^More/ },
  { name: 'session-subjects', path: '/session', role: 'parent', config: STUDENT, button: /Morning Time/ },
  // A child's first lesson on a device opens with the Meet Bede introduction.
  { name: 'meet-bede', path: '/session', role: 'child', config: STUDENT },
  { name: 'classroom', path: '/classroom', role: 'educator', expand: true },
  { name: 'classroom-setup', path: '/classroom-setup', role: 'parent' },
  { name: 'educator-enroll', path: '/educator-enroll', role: null },
]

function mock(role) {
  return (r) => {
    const u = new URL(r.request().url())
    const p = u.pathname.replace(/^\/api/, '')
    const json = (j) => r.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify(j) })
    if (p === '/auth/validate') return json({ valid: true, role, locale: 'en' })
    if (p === '/auth/locales') return json({ locales: ['en', 'es'], toggle: 'es' })
    if (p === '/auth/educator-mode') return json({ enabled: true })
    if (p === '/pod/configs' && r.request().method() === 'GET') return json([STUDENT, STUDENT2])
    if (p.startsWith('/pod/configs/')) return json(STUDENT)
    if (p === '/pod/child-pins') return json({ learners: [{ student_name: STUDENT.student_name, has_pin: true, locked: false }] })
    if (p === '/pod/roster-capacity') return json({ seats: 6, used: 2 })
    if (p === '/feedback/enabled') return json({ enabled: true })
    if (p === '/mfa/status') return json({ webauthn_keys: [], totp_enabled: false, recovery_secret: null })
    if (p === '/admin/ai-provider') return json({ configured: ['openai', 'mistral', 'anthropic'], primary: 'openai', secondary: 'mistral', override: false })
    if (p === '/admin/license') return json({ valid: true, tier: 'core', seats: 6, expires: '2027-12-31', issued: '2026-12-01', days_remaining: 394 })
    if (p === '/admin/devices') return json({ devices: [] })
    if (p === '/practice/status') return json({ enabled: true })
    if (p === '/tutor/voice') return json({ configured: false, available: false })
    if (p === '/household/profile') return json({ first_name: null })
    if (p === '/household/consent') return json({ students: [] })
    if (p.includes('/assessments')) return json([])
    if (p === '/tutor/chat') return r.fulfill({ status: 200, headers: { 'content-type': 'text/event-stream' }, body: `data: ${JSON.stringify({ type: 'text', content: 'Good morning! Let us look at the river Nile today. What do you remember about where it begins?' })}\n\ndata: {"type":"done"}\n\n` })
    return r.fulfill({ status: 404, contentType: 'application/json', body: '{"detail":"not found"}' })
  }
}

// Everything is measured inside the page.
function measureInPage(touch) {
  const W = innerWidth, H = innerHeight
  const out = { overflowX: 0, offscreen: [], overlapped: [], smallTargets: [], clipped: [], longLines: [], tallDialogs: [] }
  const doc = document.scrollingElement || document.documentElement
  out.overflowX = Math.max(0, doc.scrollWidth - W)
  // Name what sticks out: the innermost elements past the right edge.
  out.wide = out.overflowX ? [...document.querySelectorAll('body *')].filter((e) => {
    const r = e.getBoundingClientRect()
    return r.width && r.right > W + 1 && ![...e.children].some((c) => c.getBoundingClientRect().right > W + 1)
  }).slice(0, 5).map((e) => `${e.tagName}.${String(e.className).slice(0, 60)} right=${Math.round(e.getBoundingClientRect().right)}`) : []
  const label = (e) => (e.getAttribute('aria-label') || e.textContent || e.getAttribute('name') || e.getAttribute('title') || e.tagName).trim().replace(/\s+/g, ' ').slice(0, 40)
  const visible = (e) => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e); return r.width > 0 && r.height > 0 && s.visibility !== 'hidden' && s.opacity !== '0' }
  const srOnly = (e) => { const r = e.getBoundingClientRect(); return r.width <= 1 || r.height <= 1 }
  // An ancestor that scrolls sideways makes a control reachable even when it
  // is outside the screen (a toolbar row that scrolls).
  const scrollsX = (e) => { for (let a = e.parentElement; a; a = a.parentElement) { const s = getComputedStyle(a); if (/(auto|scroll)/.test(s.overflowX) && a.scrollWidth > a.clientWidth + 1) return true } return false }
  const ctrls = [...document.querySelectorAll('a[href], button, input:not([type=hidden]), select, textarea, summary, [role=button], [role=tab]')].filter((e) => visible(e) && !srOnly(e) && !e.disabled)
  for (const e of ctrls) {
    const r = e.getBoundingClientRect()
    if ((r.left < -1 || r.right > W + 1) && !scrollsX(e)) out.offscreen.push({ el: label(e), left: Math.round(r.left), right: Math.round(r.right) })
    // A checkbox or radio is reached through its label.
    let t = r
    if (/^(checkbox|radio)$/.test(e.type || '')) { const l = e.closest('label') || (e.id && document.querySelector(`label[for="${e.id}"]`)); if (l) t = l.getBoundingClientRect() }
    // Links inside running text are exempt from the target size (WCAG 2.5.8).
    const inline = e.tagName === 'A' && getComputedStyle(e).display === 'inline'
    if (touch && !inline && (t.width < 44 || t.height < 44) && (t.width < 24 || t.height < 24 || e.tagName === 'BUTTON')) out.smallTargets.push({ el: label(e), w: Math.round(t.width), h: Math.round(t.height) })
  }
  // An open dialog, menu or drawer: a positioned layer that says it is one,
  // or that covers a quarter of the screen. A small floating button is not.
  const openLayer = (el) => {
    for (let a = el; a && a !== document.body; a = a.parentElement) {
      const st = getComputedStyle(a)
      if (st.position !== 'fixed' && st.position !== 'absolute') continue
      const r = a.getBoundingClientRect()
      const named = a.matches('[role=dialog], [role=menu], [role=listbox], [aria-modal=true]') ||
        // a panel its button opened (aria-expanded, aria-controls)
        (a.id && document.querySelector(`[aria-expanded="true"][aria-controls="${a.id}"]`))
      if (named || r.width * r.height >= 0.25 * W * H) return a
    }
    return null
  }
  // Covered controls: bring each into view and ask what is on top of it.
  for (const e of ctrls) {
    if (e.closest('[aria-hidden=true]')) continue
    e.scrollIntoView({ block: 'center', inline: 'nearest' })
    const r = e.getBoundingClientRect()
    const x = Math.min(Math.max(r.left + r.width / 2, 1), W - 1), y = Math.min(Math.max(r.top + r.height / 2, 1), H - 1)
    if (r.right < 0 || r.left > W) continue
    const hit = document.elementFromPoint(x, y)
    if (hit && hit !== e && !e.contains(hit) && !hit.contains(e) && !(e.labels && [...e.labels].some((l) => l.contains(hit)))) {
      // Pointer-transparent overlays are not a problem.
      if (getComputedStyle(hit).pointerEvents === 'none') continue
      // Controls behind an open dialog, menu or drawer are covered on purpose.
      if (openLayer(hit) && !openLayer(hit).contains(e)) continue
      out.overlapped.push({ el: label(e), by: label(hit) })
    }
  }
  window.scrollTo(0, 0)
  for (const e of document.querySelectorAll('body *')) {
    if (!visible(e) || srOnly(e)) continue
    const s = getComputedStyle(e)
    const own = [...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())
    if (own && /(hidden|clip)/.test(s.overflowX) && e.scrollWidth > e.clientWidth + 2 && s.textOverflow !== 'ellipsis') out.clipped.push({ el: label(e), sw: e.scrollWidth, cw: e.clientWidth })
    if (W >= 1280 && (e.tagName === 'P' || e.tagName === 'LI') && e.textContent.trim().length > 120) {
      const ch = e.getBoundingClientRect().width / (parseFloat(s.fontSize) * 0.5)
      if (ch > 95) out.longLines.push({ el: label(e), ch: Math.round(ch) })
    }
  }
  for (const d of document.querySelectorAll('[role=dialog], [aria-modal=true]')) {
    if (!visible(d)) continue
    const r = d.getBoundingClientRect()
    let scrolls = false
    for (let a = d; a; a = a.parentElement) { const s = getComputedStyle(a); if (/(auto|scroll)/.test(s.overflowY) && a.scrollHeight > a.clientHeight) { scrolls = true; break } }
    if (r.height > H + 1 && !scrolls && getComputedStyle(d).position === 'fixed') out.tallDialogs.push({ el: label(d), h: Math.round(r.height) })
  }
  const dedupe = (a) => [...new Map(a.map((x) => [JSON.stringify(x), x])).values()]
  for (const k of Object.keys(out)) if (Array.isArray(out[k])) out[k] = dedupe(out[k])
  return out
}

async function openPanels(p) {
  await p.evaluate(() => document.querySelectorAll('details').forEach((d) => { d.open = true }))
  for (let i = 0; i < 2; i++) {
    const n = await p.evaluate(() => {
      let c = 0
      for (const b of document.querySelectorAll('button[aria-expanded="false"]')) {
        if (b.closest('header') || b.closest('nav')) continue
        b.click(); c++
      }
      return c
    })
    if (!n) break
    await p.waitForTimeout(300)
  }
}

;(async () => {
  const browser = await chromium.launch()
  const rows = []
  const run = async (name, w, h, scale, zoom, open) => {
    const touch = w <= TOUCH_MAX_WIDTH
    // Browser zoom shrinks the CSS viewport and raises the device pixel ratio.
    const z = zoom || 1
    const ctx = await browser.newContext({ viewport: { width: Math.round(w / z), height: Math.round(h / z) }, hasTouch: touch, deviceScaleFactor: z })
    const p = await ctx.newPage()
    p.setDefaultTimeout(10000)
    const errors = []
    p.on('pageerror', (e) => errors.push(String(e).slice(0, 120)))
    // One stuck page must not stall the whole matrix.
    const opened = await Promise.race([open(p).then(() => true), new Promise((r) => setTimeout(() => r(false), 30000))])
    if (!opened) { errors.push('page did not finish opening in 30s') }
    await p.waitForTimeout(200)
    const m = await Promise.race([p.evaluate(measureInPage, touch), new Promise((_, j) => setTimeout(() => j(new Error('measure timed out')), 60000))])
      .catch((e) => ({ overflowX: 0, offscreen: [], overlapped: [], smallTargets: [], clipped: [], longLines: [], tallDialogs: [], timeout: String(e) }))
    if (m.timeout) errors.push(m.timeout)
    const row = { screen: name, viewport: `${w}x${h}`, scale, zoom: zoom || 1, ...m, errors }
    row.fail = !!m.timeout || m.overflowX > 1 || m.offscreen.length > 0 || m.overlapped.length > 0 || m.tallDialogs.length > 0
    rows.push(row)
    const flag = row.fail ? 'FAIL' : 'ok  '
    console.log(flag, name.padEnd(24), `${w}x${h}`.padEnd(10), `${scale}%`.padEnd(5), zoom ? `zoom${zoom}` : '', 'overflowX', m.overflowX, 'off', m.offscreen.length, 'over', m.overlapped.length, 'small', m.smallTargets.length, 'clip', m.clipped.length, 'long', m.longLines.length)
    await ctx.close()
  }

  if (ONLY !== 'app') {
    for (const pg of wizardPages()) {
      const html = fs.readFileSync(pg.file, 'utf8')
      for (const [w, h] of VPS) await run(pg.name, w, h, 100, 0, (p) => p.setContent(html))
      await run(pg.name, 1366, 768, 100, 2, (p) => p.setContent(html))
    }
  }
  if (ONLY !== 'wizard') {
    const only = process.env.SCREENS ? process.env.SCREENS.split(',') : null
    for (const s of APP_SCREENS) {
      if (only && !only.includes(s.name)) continue
      const open = (scale) => async (p) => {
        await p.addInitScript(([t, role, cfg, scale]) => {
          localStorage.setItem('bede-text-scale', String(scale))
          if (role) sessionStorage.setItem('agnus-dei-session', JSON.stringify({ state: { token: t, role, locale: 'en', sessionConfig: cfg, podStudents: [] }, version: 0 }))
        }, [s.role ? token(s.role) : null, s.role, s.config || null, scale])
        await p.route(/\/api\//, mock(s.role))
        await p.goto(APP + s.path)
        await p.waitForTimeout(1800)
        if (s.button) { await p.getByRole('button', { name: s.button }).first().click().catch(() => {}); await p.waitForTimeout(800) }
        if (s.click) { await p.getByText(s.click, { exact: false }).first().click().catch(() => {}); await p.waitForTimeout(800) }
        if (s.expand) await openPanels(p)
      }
      for (const [w, h] of VPS) for (const sc of SCALES) await run('app/' + s.name, w, h, sc, 0, open(sc))
      if (process.env.ZOOM !== '0') await run('app/' + s.name, 1366, 768, 100, 2, open(100))
    }
  }
  await browser.close()
  if (process.env.OUT) fs.writeFileSync(process.env.OUT, JSON.stringify(rows, null, 1))
  const failed = rows.filter((r) => r.fail)
  console.log(`\n${rows.length} checks, ${failed.length} failing`)
  process.exit(failed.length ? 1 : 0)
})()
