/**
 * The public site's own accessibility menu (`site/assets/a11y-early.js` and
 * `site/assets/a11y-menu.js`), run for real against the real pages.
 *
 * Same shape as surveyForms.test.ts beside it: load a page's markup into a
 * real DOM, evaluate the real scripts, and assert what a visitor would get.
 * What a DOM cannot show (layout at 320px and 200% zoom, the dialog fitting
 * and scrolling, axe with the menu open) is checked in real Chromium by
 * scripts/site-accessibility-check.mjs, run by hand.
 */
import { readFileSync, readdirSync, existsSync } from 'node:fs'
import { join } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const SITE = join(__dirname, '../../site')
const EARLY = readFileSync(join(SITE, 'assets/a11y-early.js'), 'utf8')
const MENU = readFileSync(join(SITE, 'assets/a11y-menu.js'), 'utf8')
const KEY = 'bede-site-a11y'

const PAGES = [
  'index.html',
  ...readdirSync(SITE, { withFileTypes: true })
    .filter((d) => d.isDirectory() && existsSync(join(SITE, d.name, 'index.html')))
    .map((d) => `${d.name}/index.html`),
]

function mount(file = 'index.html') {
  const html = readFileSync(join(SITE, file), 'utf8')
  document.documentElement.removeAttribute('class')
  document.documentElement.removeAttribute('style')
  document.documentElement.innerHTML = html.replace(/^[\s\S]*?<html[^>]*>/, '').replace(/<\/html>[\s\S]*$/, '')
  // Scripts in innerHTML never run; run the two in the order the page loads them.
  // eslint-disable-next-line no-new-func
  new Function(EARLY)()
  // eslint-disable-next-line no-new-func
  new Function(MENU)()
  return {
    trigger: () => document.querySelector('button.a11y-trigger') as HTMLButtonElement,
    overlay: () => document.querySelector('.a11y-overlay') as HTMLElement,
    panel: () => document.getElementById('a11y-panel') as HTMLElement,
    toggle: (name: string) => document.querySelector(`[data-a11y="${name}"]`) as HTMLButtonElement,
    larger: () => document.querySelector('button[aria-label="Larger text"]') as HTMLButtonElement,
    smaller: () => document.querySelector('button[aria-label="Smaller text"]') as HTMLButtonElement,
  }
}

const root = () => document.documentElement
const esc = () => document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))

beforeEach(() => localStorage.clear())
afterEach(() => vi.restoreAllMocks())

describe('the trigger', () => {
  it.each(PAGES)('%s: becomes a labelled button right after the skip link', (file) => {
    const m = mount(file)
    const trigger = m.trigger()
    expect(trigger, file).not.toBeNull()
    expect(trigger.textContent).toBe('Accessibility')
    expect(trigger.getAttribute('aria-haspopup')).toBe('dialog')
    expect(trigger.getAttribute('aria-expanded')).toBe('false')
    const focusable = [...document.querySelectorAll('a[href], button')]
    expect(focusable[0].classList.contains('skip-link'), file).toBe(true)
    expect(focusable[1]).toBe(trigger)
    expect(document.querySelector('footer a[href="/accessibility/"]'), file).not.toBeNull()
  })
})

describe('the dialog', () => {
  it('opens with focus inside, makes the page behind inert, and Escape returns focus', () => {
    const m = mount()
    m.trigger().focus()
    m.trigger().click()
    expect(m.overlay().hidden).toBe(false)
    expect(m.trigger().getAttribute('aria-expanded')).toBe('true')
    expect(document.activeElement).toBe(m.panel())
    expect(m.panel().getAttribute('role')).toBe('dialog')
    expect(m.panel().getAttribute('aria-modal')).toBe('true')
    expect(document.getElementById(m.panel().getAttribute('aria-labelledby')!)!.textContent).toBe('Accessibility')
    for (const child of document.body.children) {
      if (child !== m.overlay()) expect(child.hasAttribute('inert'), child.tagName).toBe(true)
    }
    esc()
    expect(m.overlay().hidden).toBe(true)
    expect(document.activeElement).toBe(m.trigger())
    expect(document.querySelectorAll('body > [inert]')).toHaveLength(0)
  })

  it('the Close button closes it and returns focus', () => {
    const m = mount()
    m.trigger().click()
    ;(document.querySelector('.a11y-close') as HTMLButtonElement).click()
    expect(m.overlay().hidden).toBe(true)
    expect(document.activeElement).toBe(m.trigger())
  })

  it('leaves anything already inert alone when it closes', () => {
    const m = mount()
    const already = document.createElement('div')
    already.setAttribute('inert', '')
    document.body.appendChild(already)
    m.trigger().click()
    esc()
    expect(already.hasAttribute('inert')).toBe(true)
  })

  it('links to the statement and offers no condition-named setting or font', () => {
    const m = mount()
    m.trigger().click()
    expect(m.panel().querySelector('a[href="/accessibility/"]')).not.toBeNull()
    expect(m.panel().textContent).not.toMatch(/dyslexi|adhd|autis|seizure|epilep|blind|font|translat|profile/i)
  })
})

describe('the choices', () => {
  it.each([
    ['links', 'a11y-links'],
    ['spacing', 'a11y-spacing'],
    ['lines', 'a11y-lines'],
    ['contrast', 'a11y-contrast'],
    ['calm', 'a11y-calm'],
  ])('%s toggles %s on <html> and its pressed state', (name, cls) => {
    const m = mount()
    m.trigger().click()
    m.toggle(name).click()
    expect(root().classList.contains(cls)).toBe(true)
    expect(m.toggle(name).getAttribute('aria-pressed')).toBe('true')
    expect(m.toggle(name).textContent).toMatch(/On$/)
    m.toggle(name).click()
    expect(root().classList.contains(cls)).toBe(false)
    expect(m.toggle(name).getAttribute('aria-pressed')).toBe('false')
  })

  it('the On/Off word is hidden from screen readers, which hear aria-pressed', () => {
    const m = mount()
    const state = m.toggle('links').querySelector('.a11y-state')!
    expect(state.getAttribute('aria-hidden')).toBe('true')
  })

  it('text size steps from 100% to 200% on the root and stops at each end', () => {
    const m = mount()
    m.trigger().click()
    expect(m.smaller().getAttribute('aria-disabled')).toBe('true')
    const seen: string[] = []
    for (let i = 0; i < 8; i++) {
      m.larger().click()
      seen.push(root().style.fontSize)
    }
    expect(seen.slice(0, 5)).toEqual(['112.5%', '125%', '150%', '175%', '200%'])
    expect(seen.at(-1)).toBe('200%')
    expect(m.larger().getAttribute('aria-disabled')).toBe('true')
    expect(root().classList.contains('a11y-big')).toBe(true)
    expect(document.querySelector('.a11y-size-value')!.textContent).toBe('200%')
    for (let i = 0; i < 8; i++) m.smaller().click()
    expect(root().style.fontSize).toBe('')
    expect(root().classList.contains('a11y-big')).toBe(false)
  })
})

describe('remembering', () => {
  it('saves one key and the next page applies it before the menu runs', () => {
    let m = mount()
    m.trigger().click()
    m.larger().click()
    m.toggle('contrast').click()
    expect(JSON.parse(localStorage.getItem(KEY)!)).toEqual({ scale: 112.5, contrast: true })
    expect(Object.keys(localStorage)).toEqual([KEY])

    // A fresh page: only the early script, which runs in <head>.
    document.documentElement.removeAttribute('class')
    document.documentElement.removeAttribute('style')
    // eslint-disable-next-line no-new-func
    new Function(EARLY)()
    expect(root().style.fontSize).toBe('112.5%')
    expect(root().classList.contains('a11y-contrast')).toBe(true)

    m = mount('faq/index.html')
    m.trigger().click()
    expect(m.toggle('contrast').getAttribute('aria-pressed')).toBe('true')
    expect(document.querySelector('.a11y-size-value')!.textContent).toBe('112.5%')
  })

  it('Reset turns everything off and removes the key', () => {
    const m = mount()
    m.trigger().click()
    m.larger().click()
    for (const n of ['links', 'spacing', 'lines', 'contrast', 'calm']) m.toggle(n).click()
    ;(document.querySelector('.a11y-reset') as HTMLButtonElement).click()
    expect(localStorage.getItem(KEY)).toBeNull()
    expect(root().className).not.toMatch(/a11y-/)
    expect(root().style.fontSize).toBe('')
  })

  it('ignores a malformed or hostile stored value', () => {
    localStorage.setItem(KEY, JSON.stringify({ scale: 9999, contrast: 'yes', evil: true }))
    // The early script alone, as in <head> before the menu loads.
    document.documentElement.removeAttribute('class')
    document.documentElement.removeAttribute('style')
    // eslint-disable-next-line no-new-func
    new Function(EARLY)()
    expect(root().style.fontSize).toBe('')
    expect(root().className).not.toMatch(/a11y-/)
    mount()
    expect(root().style.fontSize).toBe('')
    expect(root().className).not.toMatch(/a11y-/)
    localStorage.setItem(KEY, '{not json')
    expect(() => mount()).not.toThrow()
  })

  it('still works for the visit when the browser blocks storage', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
      throw new Error('SecurityError')
    })
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
      throw new Error('QuotaExceededError')
    })
    vi.spyOn(Storage.prototype, 'removeItem').mockImplementation(() => {
      throw new Error('SecurityError')
    })
    const m = mount()
    m.trigger().click()
    m.toggle('spacing').click()
    m.larger().click()
    expect(root().classList.contains('a11y-spacing')).toBe(true)
    expect(root().style.fontSize).toBe('112.5%')
    esc()
    expect(document.activeElement).toBe(m.trigger())
  })
})

describe('what the menu may not do', () => {
  it('contacts no other origin and touches no other storage', () => {
    for (const src of [EARLY, MENU]) {
      const code = src.replace(/\/\*[\s\S]*?\*\/|\/\/[^\n]*/g, '')
      expect(code).not.toMatch(/https?:|fetch\(|XMLHttpRequest|sendBeacon|WebSocket|import\(|document\.cookie|sessionStorage/)
      expect(code.match(/localStorage\.\w+\(([^)]*)\)/g)!.every((c) => /KEY/.test(c))).toBe(true)
    }
  })

  it('the privacy page lists the key it uses', () => {
    const privacy = readFileSync(join(SITE, 'privacy/index.html'), 'utf8')
    expect(privacy).toContain(`<code>${KEY}</code>`)
    expect(EARLY).toContain(`var KEY = "${KEY}"`)
    expect(MENU).toContain(`var KEY = "${KEY}"`)
  })
})
