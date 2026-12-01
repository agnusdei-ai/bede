import { useCallback, useEffect, useId, useRef, useState } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent, MouseEvent as ReactMouseEvent, ReactNode } from 'react'
import { Menu, X } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import { BAR_PANEL_CLASS, MORE_PANEL_TOP_CLASS, MORE_WORD_CLASS, NARROW_BUTTON_PADDING_CLASS } from '../utils/lessonHeaderLayout'

/** The class a More menu row uses: a full-width button with its name
 * written out, at least 44px tall. */
export const MORE_ITEM_CLASS =
  'flex w-full min-h-[44px] items-center gap-2 rounded-lg px-3 py-2 text-left text-sm text-navy-800 hover:bg-sage-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-navy-400 disabled:opacity-40'

/** Marks a row the arrow keys move between. */
export const MORE_ITEM_ATTR = 'data-more-item'

/** A phone is a viewport narrower than this many CSS pixels. A phone gets More
 * as a full-height sheet; anything wider (a tablet, a landscape phone that
 * is wider than this) keeps the dropdown. The one viewport breakpoint in the
 * top bar, and it is about the DEVICE, not the text: the sheet is a choice
 * between two whole screens, and a sheet at 200% text is still a sheet. */
export const MORE_SHEET_MAX_PX = 767

/** The phone sheet: the panel fills the screen, scrolls inside itself, and
 * drops the dropdown's border and corners. The variant is an arbitrary media
 * query (`[@media(max-width:767px)]`), the same number as MORE_SHEET_MAX_PX:
 * Tailwind 3 in this repo has no `max-md:` variant, and a class it does not
 * generate shows nothing, which is how the sheet's Close button had no height
 * until this was caught in Chromium. Its classes come after the dropdown's in
 * the cascade, so they win. */
export const MORE_SHEET_CLASS =
  '[@media(max-width:767px)]:inset-0 [@media(max-width:767px)]:h-dvh [@media(max-width:767px)]:max-h-none [@media(max-width:767px)]:w-full [@media(max-width:767px)]:z-30 [@media(max-width:767px)]:rounded-none [@media(max-width:767px)]:border-0 [@media(max-width:767px)]:py-0'

/** The sheet's own header: its name and the Close button, sticky at the top
 * of the scrolling sheet. Hidden on a tablet, where the dropdown needs no
 * close button. Close keeps clear of TextSizeControl, which floats at the
 * top right over it (pr-16 is 4rem, beyond its 0.75rem inset and 44px). */
export const MORE_SHEET_HEADER_CLASS =
  'sticky top-0 z-10 hidden flex-wrap items-center gap-2 border-b border-sage-100 bg-parchment-50 py-2 pl-3 pr-16 [@media(max-width:767px)]:flex'

/** Whether the viewport is phone-sized (see MORE_SHEET_MAX_PX). */
export const isPhoneViewport = (): boolean =>
  typeof window !== 'undefined' && typeof window.matchMedia === 'function'
  && window.matchMedia(`(max-width: ${MORE_SHEET_MAX_PX}px)`).matches

const FOCUSABLE =
  'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])'

/** False when the row or anything between it and the panel is display:none.
 * A row can be in the DOM and hidden by the bar's width (Orator's Studio is a
 * row only where the bar has no room for its button), and focusing a hidden
 * row silently does nothing, which left focus on the More button. */
const shown = (el: HTMLElement, panel: HTMLElement): boolean => {
  for (let node: HTMLElement | null = el; node && node !== panel; node = node.parentElement) {
    if (getComputedStyle(node).display === 'none') return false
  }
  return true
}

const itemsIn = (panel: HTMLElement | null): HTMLElement[] =>
  panel
    ? Array.from(panel.querySelectorAll<HTMLElement>(`[${MORE_ITEM_ATTR}]:not([disabled])`)).filter((el) => shown(el, panel))
    : []

const focusablesIn = (panel: HTMLElement): HTMLElement[] =>
  Array.from(panel.querySelectorAll<HTMLElement>(FOCUSABLE)).filter((el) => shown(el, panel))

/** One labelled group of rows inside More (This lesson, Look and sound,
 * Grown-ups). The heading is small and says what the rows share; the group is
 * named by it, so a screen reader announces the same words a sighted reader
 * sees. */
export function MoreGroup({ title, children }: { title: string; children: ReactNode }) {
  const headingId = useId()
  return (
    <div role="group" aria-labelledby={headingId} className="border-t border-sage-100 pt-1 first:border-t-0">
      <p id={headingId} className="px-3 pb-0.5 pt-2 text-xs font-semibold uppercase tracking-wide text-sage-700">{title}</p>
      {children}
    </div>
  )
}

/**
 * The lesson top bar's More menu: everything that is not the subject or one
 * of the two studios, each row with its name written out (owner direction
 * 2026-11-29, ported from the demo's MoreMenu in #941).
 *
 * On a phone it opens as a full-height sheet with its own sticky header and
 * Close button; on a tablet it stays a dropdown under the button (MORE_SHEET_*).
 *
 * A disclosure, not an ARIA menu: the button says whether it is open
 * (aria-expanded) and which panel it controls, the panel is a labelled group
 * of ordinary buttons, and each button's accessible name is its own visible
 * text. One row (the background theme) opens a picker of its own, which a
 * role="menu" could not hold honestly.
 *
 * Focus. Opening it on a phone moves focus to the sheet's Close button, and
 * Tab and Shift+Tab stay inside the sheet while it is open, so focus never
 * walks into the page behind it. Escape, Close and any row that closes the
 * menu hand focus back to the More button, unless the row itself moved focus
 * somewhere (a picker or a dialog it opened keeps its own focus).
 *
 * Keyboard: Escape closes it and puts focus back on the button; opening it
 * from the keyboard on a tablet moves focus to the first row; Up and Down (and
 * Home and End) move between rows while a row has focus, and leave alone
 * anything a row opened. A tap outside closes it.
 */
export default function MoreMenu({ label, children }: {
  /** The button's name, written out at every width. */
  label: string
  /** The rows; `close` shuts the menu, for rows that open something else. */
  children: (close: () => void) => ReactNode
}) {
  const { t } = useTranslation()
  const panelId = useId()
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const panelRef = useRef<HTMLDivElement>(null)
  const closeRef = useRef<HTMLButtonElement>(null)
  const focusFirstRef = useRef(false)
  const returnFocusRef = useRef(false)

  // A row closing the menu: return focus to More only if nothing else took it.
  const closeFromRow = useCallback(() => {
    returnFocusRef.current = true
    setOpen(false)
  }, [])
  const dismiss = useCallback(() => {
    setOpen(false)
    buttonRef.current?.focus()
  }, [])

  useEffect(() => {
    if (open) return
    if (!returnFocusRef.current) return
    returnFocusRef.current = false
    const active = document.activeElement
    if (!active || active === document.body) buttonRef.current?.focus()
  }, [open])

  useEffect(() => {
    if (!open) return
    if (isPhoneViewport()) {
      focusFirstRef.current = false
      closeRef.current?.focus()
    } else if (focusFirstRef.current) {
      focusFirstRef.current = false
      itemsIn(panelRef.current)[0]?.focus()
    }
    const onDown = (e: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { setOpen(false); buttonRef.current?.focus(); return }
      const panel = panelRef.current
      if (e.key === 'Tab' && panel && isPhoneViewport()) {
        // The sheet is modal on a phone: Tab wraps inside it, whatever has focus.
        const all = focusablesIn(panel)
        if (all.length === 0) return
        const first = all[0]
        const last = all[all.length - 1]
        const active = document.activeElement
        const outside = !active || !panel.contains(active)
        if (e.shiftKey && (outside || active === first)) { e.preventDefault(); last.focus() }
        else if (!e.shiftKey && (outside || active === last)) { e.preventDefault(); first.focus() }
      }
    }
    document.addEventListener('pointerdown', onDown)
    window.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('pointerdown', onDown)
      window.removeEventListener('keydown', onKey)
    }
  }, [open])

  const onToggle = (e: ReactMouseEvent<HTMLButtonElement>) => {
    // detail 0: activated from the keyboard (Enter or Space), not a tap.
    focusFirstRef.current = !open && e.detail === 0
    setOpen((v) => !v)
  }

  const onPanelKey = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) return
    // Only when a row itself has focus. A row can open something of its own
    // (the theme picker's swatches, Orator's Studio's panel), and those keys
    // belong to whatever is focused there, not to the menu.
    const items = itemsIn(panelRef.current)
    const at = items.indexOf(document.activeElement as HTMLElement)
    if (at === -1) return
    const next = e.key === 'Home' ? 0
      : e.key === 'End' ? items.length - 1
      : e.key === 'ArrowDown' ? (at + 1) % items.length
      : (at - 1 + items.length) % items.length
    e.preventDefault()
    items[next].focus()
  }

  return (
    <div ref={rootRef} className="relative shrink-0" data-testid="more-menu">
      <button
        ref={buttonRef} type="button" onClick={onToggle}
        aria-expanded={open} aria-controls={panelId} title={label}
        className={`inline-flex min-h-[44px] min-w-[44px] items-center justify-center gap-1.5 whitespace-nowrap rounded-lg border border-sage-300 bg-white px-2.5 py-2 text-sm font-medium text-navy-700 hover:bg-sage-50 short:py-1 short:leading-none ${NARROW_BUTTON_PADDING_CLASS}`}
      >
        {/* The word is always shown, at every width: a family should never
            have to guess what the button holds (owner direction 2026-12-01).
            It is still the button's accessible name, and its title names it
            on a tap (TouchTitles). */}
        <Menu size={16} aria-hidden="true" /><span className={MORE_WORD_CLASS}>{label}</span>
      </button>
      {open && (
        <div
          ref={panelRef} id={panelId} role="group" aria-label={label} onKeyDown={onPanelKey}
          data-testid="more-menu-panel"
          className={`${BAR_PANEL_CLASS} ${MORE_PANEL_TOP_CLASS} ${MORE_SHEET_CLASS} overflow-y-auto rounded-xl border border-sage-200 bg-parchment-50 py-2 shadow-lg`}
        >
          <div className={MORE_SHEET_HEADER_CLASS}>
            {/* Not truncated: at 200% text on a phone "More" must read whole,
                so Close wraps onto its own line instead (flex-wrap). */}
            <h2 className="shrink-0 text-base font-semibold text-navy-800">{label}</h2>
            <button
              ref={closeRef} type="button" onClick={dismiss}
              className="ml-auto inline-flex min-h-[44px] shrink-0 items-center gap-1.5 rounded-lg border border-sage-300 bg-white px-3 py-2 text-sm font-medium text-navy-700 hover:bg-sage-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-navy-400"
            >
              <X size={16} aria-hidden="true" /> {t('moreMenu.close')}
            </button>
          </div>
          {children(closeFromRow)}
        </div>
      )}
    </div>
  )
}
