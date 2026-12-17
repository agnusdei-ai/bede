import { useEffect, useLayoutEffect, useRef, useState } from 'react'

/**
 * A tooltip for every icon control, on a phone, a tablet and a desktop.
 *
 * Owner direction 2026-12-03: every icon has a tooltip whatever the device.
 * A browser shows a control's `title` only on mouse hover, a phone or tablet
 * never hovers, and many icon controls carried no `title` at all (an audit
 * found 192 such buttons and links across the two apps). This listens once,
 * for the whole page, and shows the control's name just below it:
 *
 * - a TAP (touch or pen) on any control that has a `title` or holds an icon
 *   (`svg`): shown for TOUCH_TITLE_MS, and the tap still does what it does,
 *   so the controls are learned by using them;
 * - a MOUSE resting on an icon control with no `title`, after HOVER_DELAY_MS
 *   (one that has a `title` already gets the browser's own tooltip, so this
 *   stays out of its way);
 * - KEYBOARD focus on such a control (after a key was pressed, not a
 *   click), which a browser never tooltips.
 *
 * The words are the control's `title`, else its `aria-label`, else its own
 * visible text. A control that draws its own label (IconButton, marked
 * `data-own-tooltip`) is left to it, so two never show at once.
 *
 * Clamped into the viewport, flipped above when there is no room below, and
 * dismissed on scroll or resize, since its position was measured at the time.
 * Decorative for assistive technology (`aria-hidden`): every such control
 * already carries an accessible name of its own.
 *
 * Mirror of homeschool-tutor/src/components/TouchTitles.tsx; demo/src/TouchTitles.test.ts keeps the two the same.
 */
export const TOUCH_TITLE_MS = 1600
export const HOVER_DELAY_MS = 400
const GAP = 6
const EDGE = 8
const MAX_CHARS = 120
const CONTROL = 'button, a[href], [role="button"], label, summary'

/** The control a pointer or focus event belongs to, if it should get a tip. */
export function tipControl(target: EventTarget | null): HTMLElement | null {
  const el = target instanceof Element ? target.closest<HTMLElement>(CONTROL) : null
  if (!el || el.closest('[data-own-tooltip]')) return null
  if (!el.hasAttribute('title') && !el.querySelector('svg')) return null
  return el
}

/** The words a control's tip shows: its title, else its accessible name. */
export function tipText(el: HTMLElement): string {
  const raw = el.getAttribute('title') || el.getAttribute('aria-label') || el.textContent || ''
  const text = raw.replace(/\s+/g, ' ').trim()
  return text.length > MAX_CHARS ? `${text.slice(0, MAX_CHARS - 1)}…` : text
}

export default function TouchTitles() {
  const [tip, setTip] = useState<{ text: string; top: number; bottom: number; center: number } | null>(null)
  const [place, setPlace] = useState<{ left: number; top: number } | null>(null)
  const ref = useRef<HTMLSpanElement>(null)

  useEffect(() => {
    let touch = false
    let keyboard = false
    let timer: ReturnType<typeof setTimeout> | null = null
    let shownFor: HTMLElement | null = null
    const clear = () => { if (timer) clearTimeout(timer); timer = null }
    const hide = () => { clear(); shownFor = null; setTip(null) }
    const show = (control: HTMLElement) => {
      const text = tipText(control)
      if (!text) return false
      const r = control.getBoundingClientRect()
      shownFor = control
      setTip({ text, top: r.top, bottom: r.bottom, center: r.left + r.width / 2 })
      return true
    }
    const key = () => { keyboard = true }
    const down = (event: PointerEvent) => {
      keyboard = false
      touch = event.pointerType === 'touch' || event.pointerType === 'pen'
      if (!touch) hide()
    }
    const click = (event: MouseEvent) => {
      if (!touch) return
      const control = tipControl(event.target)
      if (!control) return
      clear()
      if (show(control)) timer = setTimeout(hide, TOUCH_TITLE_MS)
    }
    const over = (event: PointerEvent) => {
      if (event.pointerType !== 'mouse') return
      const control = tipControl(event.target)
      if (!control || control === shownFor || control.hasAttribute('title')) return
      clear()
      timer = setTimeout(() => { timer = null; show(control) }, HOVER_DELAY_MS)
    }
    const out = (event: PointerEvent) => {
      if (event.pointerType !== 'mouse') return
      const control = tipControl(event.target)
      const next = event.relatedTarget instanceof Node ? event.relatedTarget : null
      if (control && next && control.contains(next)) return
      hide()
    }
    const focusIn = (event: FocusEvent) => {
      const control = tipControl(event.target)
      if (!control || !keyboard) return
      clear()
      show(control)
    }
    document.addEventListener('keydown', key, true)
    document.addEventListener('pointerdown', down, true)
    document.addEventListener('click', click, true)
    document.addEventListener('pointerover', over, true)
    document.addEventListener('pointerout', out, true)
    document.addEventListener('focusin', focusIn, true)
    document.addEventListener('focusout', hide, true)
    window.addEventListener('scroll', hide, true)
    window.addEventListener('resize', hide)
    return () => {
      clear()
      document.removeEventListener('keydown', key, true)
      document.removeEventListener('pointerdown', down, true)
      document.removeEventListener('click', click, true)
      document.removeEventListener('pointerover', over, true)
      document.removeEventListener('pointerout', out, true)
      document.removeEventListener('focusin', focusIn, true)
      document.removeEventListener('focusout', hide, true)
      window.removeEventListener('scroll', hide, true)
      window.removeEventListener('resize', hide)
    }
  }, [])

  useLayoutEffect(() => {
    if (!tip || !ref.current) { setPlace(null); return }
    const { width, height } = ref.current.getBoundingClientRect()
    const vw = window.innerWidth
    const vh = window.innerHeight
    const left = Math.min(Math.max(EDGE, tip.center - width / 2), Math.max(EDGE, vw - width - EDGE))
    const below = tip.bottom + GAP
    const top = below + height + EDGE <= vh ? below : Math.max(EDGE, tip.top - GAP - height)
    setPlace({ left, top })
  }, [tip])

  if (!tip) return null
  return (
    <span
      ref={ref} aria-hidden="true" data-testid="touch-title"
      style={{ position: 'fixed', left: place?.left ?? -9999, top: place?.top ?? -9999, maxWidth: `calc(100vw - ${2 * EDGE}px)` }}
      className="pointer-events-none z-[60] rounded-md bg-navy-800 px-2 py-1 text-xs font-medium text-white shadow-lg"
    >
      {tip.text}
    </span>
  )
}
