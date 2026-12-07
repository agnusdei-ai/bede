// Walks the backup setup pages in real Chromium against serve_sample.py and
// records what a person would meet: screenshots of each step and state (the
// recovery key and any typed part are masked, so no key reaches an image),
// keyboard-only completion, where focus lands after an error, tap-target
// sizes, and sideways scrolling at phone width and at 200% text.
//
//   node browser_check.cjs <base-url> <out-dir> <journey>
//   journey: phone | keyboard | later
// Prints one JSON line of findings; exits 1 if any check failed.
const { chromium } = require('playwright')
const fs = require('fs')
const path = require('path')

const [base, out, journey, volumes] = process.argv.slice(2)
fs.mkdirSync(out, { recursive: true })
const findings = { journey, checks: [], failures: [] }
const check = (name, ok, detail) => {
  findings.checks.push({ name, ok, ...(detail ? { detail } : {}) })
  if (!ok) findings.failures.push(name)
}

async function layout(page, label) {
  const m = await page.evaluate(() => {
    const small = []
    for (const el of document.querySelectorAll('button, a.button, input[type=text], label.choice, summary')) {
      const r = el.getBoundingClientRect()
      if (r.width && r.height < 43.5) small.push(`${el.tagName}:${(el.textContent || el.name || '').trim().slice(0, 30)}:${Math.round(r.height)}`)
    }
    return { sideways: document.documentElement.scrollWidth > document.documentElement.clientWidth + 1, small }
  })
  check(`${label}: no sideways scroll`, !m.sideways)
  check(`${label}: tap targets at least 44px`, m.small.length === 0, m.small.join(', '))
}

async function shot(page, name, mask = []) {
  // Masked in the site's navy (Playwright's own default is magenta).
  await page.screenshot({ path: path.join(out, `${name}.png`), fullPage: true, mask: mask.map((s) => page.locator(s)), maskColor: '#1c2438' })
}

async function readKey(page) {
  return (await page.locator('.key').innerText()).replace(/\s+/g, '-')
}

async function typeParts(page, key, wrong) {
  const parts = key.split('-').slice(1)
  for (const input of await page.locator('input[name^=g]').all()) {
    const n = Number((await input.getAttribute('name')).slice(1))
    await input.fill(wrong ? 'ZZZZZ' : parts[n - 1])
  }
}

;(async () => {
  const browser = await chromium.launch()
  const phone = journey !== 'keyboard'
  const ctx = await browser.newContext(phone
    ? { viewport: { width: 390, height: 844 }, deviceScaleFactor: 2, isMobile: true, hasTouch: true, acceptDownloads: true }
    : { viewport: { width: 1280, height: 900 }, deviceScaleFactor: 2, acceptDownloads: true })
  const page = await ctx.newPage()
  const errors = []
  page.on('pageerror', (e) => errors.push(String(e)))
  // A refused answer (422) is a page doing its job, which the browser also
  // logs as a failed load; only real script errors count here.
  page.on('console', (m) => {
    if (m.type() === 'error' && !/status of 422/.test(m.text())) errors.push(m.text())
  })
  const requests = new Set()
  page.on('request', (r) => requests.add(new URL(r.url()).host))

  if (journey === 'later') {
    await page.goto(base)
    await page.getByRole('button', { name: 'Set up later' }).click()
    await page.waitForURL('**/later')
    check('later: says incomplete', (await page.textContent('body')).includes('Backup setup incomplete'))
    await layout(page, 'later')
    await shot(page, '09-later-incomplete')
    await page.goto(base)
    check('intro after deferral: still says incomplete', (await page.textContent('body')).includes('Backup setup incomplete'))
    await shot(page, '10-intro-after-deferral')
  } else if (journey === 'phone') {
    await page.goto(base)
    await layout(page, 'intro')
    await shot(page, '01-intro')
    await page.getByRole('button', { name: 'Set up backups' }).click()
    await page.waitForURL('**/key')
    const key = await readKey(page)
    await layout(page, 'key')
    await shot(page, '02-recovery-key', ['.key'])
    // Print, then cancel it; Save, then throw the file away: neither may move
    // the page on or confirm anything.
    await page.evaluate(() => { window.print = () => {} })
    await page.getByRole('button', { name: 'Print the key' }).click()
    const [dl] = await Promise.all([page.waitForEvent('download'), page.getByRole('link', { name: 'Save the key as a file' }).click()])
    await dl.cancel()
    check('print or save does not move on', page.url().endsWith('/key'))
    await page.getByRole('button', { name: 'Continue' }).click()
    await page.waitForURL('**/key/check')
    await layout(page, 'check')
    await shot(page, '03-check-key')
    await typeParts(page, key, true)
    await page.getByRole('button', { name: 'Check' }).click()
    await page.waitForLoadState('load')
    const focused = await page.waitForFunction(() => document.activeElement?.getAttribute('role') === 'alert', null, { timeout: 5000 })
      .then(() => true, () => false)
    check('wrong parts: focus moves to the error', focused)
    check('wrong parts: says which parts', /Part \d and part \d do not match/i.test(await page.textContent('[role=alert]')))
    await shot(page, '04-check-key-wrong', ['input[name^=g]'])
    await page.getByRole('link', { name: 'Show the key again' }).click()
    check('show again: same key', (await readKey(page)) === key)
    await page.getByRole('button', { name: 'Continue' }).click()
    await typeParts(page, key, false)
    await page.getByRole('button', { name: 'Check' }).click()
    await page.waitForURL('**/destination')
    const text = await page.textContent('body')
    check('destination: no capitals in drive names', text.includes('Removable drive: Backup drive') && !text.includes('BACKUP DRIVE'))
    check('destination: startup disk left out', !text.includes('Macintosh'))
    check('destination: read-only drive named', text.includes('cannot save here'))
    // Plug in a drive while the page is open: it appears and is announced,
    // and the choice already made stays made.
    await page.getByLabel(/Removable drive: Backup drive/).check()
    fs.mkdirSync(path.join(volumes, 'TRAVEL USB'))
    fs.chmodSync(path.join(volumes, 'TRAVEL USB'), 0o777)
    await page.waitForFunction(() => /Found Travel usb/.test(document.getElementById('watch').textContent), null, { timeout: 15000 })
    check('plugged-in drive appears by itself', await page.getByLabel(/Removable drive: Travel usb/).count() === 1)
    check('choice kept when the list changes', await page.getByLabel(/Removable drive: Backup drive/).isChecked())
    await shot(page, '05b-destination-drive-plugged-in')
    fs.rmdirSync(path.join(volumes, 'TRAVEL USB'))
    await page.waitForFunction(() => /Travel usb was unplugged/.test(document.getElementById('watch').textContent), null, { timeout: 15000 })
    check('unplugged drive leaves the list', await page.getByLabel(/Removable drive: Travel usb/).count() === 0)
    check('destination: this computer marked limited', text.includes('Limited'))
    await layout(page, 'destination')
    await shot(page, '05-destination')
    await page.getByLabel(/Cloud drive folder: iCloud Drive/).check()
    await page.getByRole('button', { name: 'Continue' }).click()
    check('cloud needs its own tick', (await page.textContent('[role=alert]')).includes('tick the box'))
    await shot(page, '06-destination-cloud-needs-tick')
    await page.getByLabel(/Removable drive: Backup drive/).check()
    await page.getByRole('button', { name: 'Continue' }).click()
    await page.waitForURL('**/create')
    await layout(page, 'create')
    await shot(page, '07-create')
    await page.getByRole('button', { name: 'Create and check the backup' }).click()
    await page.waitForURL('**/result', { timeout: 300000 })
    const result = await page.textContent('body')
    check('result: recovery checked', result.includes('Recovery checked'))
    check('result: four checks passed', (await page.locator('ul.checks li.pass').count()) === 4)
    check('result: says what was not checked', result.includes('Restoring onto a different computer'))
    await layout(page, 'result')
    await shot(page, '08-result-checked')
    // 200% text at 320px wide, the narrowest phone.
    await page.setViewportSize({ width: 320, height: 640 })
    await page.addStyleTag({ content: 'html{font-size:200%}' })
    await layout(page, 'result at 320px and 200% text')
    await shot(page, '08b-result-320px-200pct-text')
    check('key never appears in page text after setup', !result.includes(key))
  } else {
    // Keyboard only: Tab to each control and press Enter or Space.
    const press = async (name) => {
      for (let i = 0; i < 40; i++) {
        await page.keyboard.press('Tab')
        const label = await page.evaluate(() => (document.activeElement?.innerText || document.activeElement?.value || '').trim())
        if (label === name) { await page.keyboard.press('Enter'); return true }
      }
      return false
    }
    await page.goto(base)
    check('keyboard: Set up backups reachable', await press('Set up backups'))
    await page.waitForURL('**/key')
    const key = await readKey(page)
    check('keyboard: Continue reachable', await press('Continue'))
    await page.waitForURL('**/key/check')
    const parts = key.split('-').slice(1)
    for (let i = 0; i < 2; i++) {
      await page.keyboard.press('Tab')
      const name = await page.evaluate(() => document.activeElement?.getAttribute('name'))
      if (name && name.startsWith('g')) await page.keyboard.type(parts[Number(name.slice(1)) - 1])
      else i--
      if (i < -5) break
    }
    await page.keyboard.press('Enter')
    await page.waitForURL('**/destination')
    let picked = false
    for (let i = 0; i < 40 && !picked; i++) {
      await page.keyboard.press('Tab')
      picked = await page.evaluate(() => document.activeElement?.type === 'radio')
    }
    // Arrow keys move between radio choices; find the working drive.
    for (let i = 0; i < 6; i++) {
      const v = await page.evaluate(() => document.activeElement?.value)
      if (v === 'r:BACKUP DRIVE') break
      await page.keyboard.press('ArrowDown')
    }
    await page.keyboard.press('Space')
    check('keyboard: destination chosen', picked && (await page.evaluate(() => [...document.querySelectorAll('input[name=dest]')].some((i) => i.value === 'r:BACKUP DRIVE' && i.checked))))
    check('keyboard: Continue on destination', await press('Continue'))
    await page.waitForURL('**/create')
    check('keyboard: Create reachable', await press('Create and check the backup'))
    await page.waitForURL('**/result', { timeout: 300000 })
    check('keyboard: finished with recovery checked', (await page.textContent('body')).includes('Recovery checked'))
    const outline = await page.evaluate(() => {
      const b = document.querySelector('button')
      b.focus()
      return getComputedStyle(b).outlineStyle
    })
    check('keyboard: focus is visible', outline !== 'none')
    await shot(page, '11-keyboard-result-desktop')
  }
  check('no script errors', errors.length === 0, errors.join(' | '))
  const elsewhere = [...requests].filter((h) => !h.startsWith('localhost'))
  check('browser asked only this computer', elsewhere.length === 0, elsewhere.join(','))
  await browser.close()
  console.log(JSON.stringify(findings))
  process.exit(findings.failures.length ? 1 : 0)
})().catch((e) => { console.error(e); process.exit(2) })
