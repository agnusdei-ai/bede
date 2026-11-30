import { useCallback, useEffect, useId, useRef, useState } from 'react'
import type { KeyboardEvent as ReactKeyboardEvent, MouseEvent as ReactMouseEvent, ReactNode } from 'react'
import { Menu } from 'lucide-react'

import { BAR_PANEL_CLASS, MORE_PANEL_TOP_CLASS, MORE_WORD_CLASS, NARROW_BUTTON_PADDING_CLASS } from '../utils/lessonHeaderLayout'

/** The class a More menu row uses: a full-width button with its name
 * written out, at least 44px tall. */
export const MORE_ITEM_CLASS =
  'flex w-full min-h-[44px] items-center gap-2 rounded-lg px-3 py-2 text-left text-sm text-navy-800 hover:bg-sage-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-navy-400 disabled:opacity-40'

/** Marks a row the arrow keys move between. */
export const MORE_ITEM_ATTR = 'data-more-item'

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

/**
 * The lesson top bar's More menu: everything that is not the subject or one
 * of the two studios, each row with its name written out (owner direction
 * 2026-11-29, ported from the demo's MoreMenu in #941).
 *
 * A disclosure, not an ARIA menu: the button says whether it is open
 * (aria-expanded) and which panel it controls, the panel is a labelled group
 * of ordinary buttons, and each button's accessible name is its own visible
 * text. One row (the background theme) opens a picker of its own, which a
 * role="menu" could not hold honestly.
 *
 * Keyboard: Escape closes it and puts focus back on the button; opening it
 * from the keyboard moves focus to the first row; Up and Down (and Home and
 * End) move between rows while a row has focus, and leave alone anything a
 * row opened. A tap outside closes it.
 */
export default function MoreMenu({ label, children }: {
  /** The button's name, written out from tablet width. */
  label: string
  /** The rows; `close` shuts the menu, for rows that open something else. */
  children: (close: () => void) => ReactNode
}) {
  const panelId = useId()
  const [open, setOpen] = useState(false)
  const rootRef = useRef<HTMLDivElement>(null)
  const buttonRef = useRef<HTMLButtonElement>(null)
  const panelRef = useRef<HTMLDivElement>(null)
  const focusFirstRef = useRef(false)
  const close = useCallback(() => setOpen(false), [])

  useEffect(() => {
    if (!open) return
    if (focusFirstRef.current) {
      focusFirstRef.current = false
      itemsIn(panelRef.current)[0]?.focus()
    }
    const onDown = (e: PointerEvent) => {
      if (rootRef.current && !rootRef.current.contains(e.target as Node)) setOpen(false)
    }
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { setOpen(false); buttonRef.current?.focus() }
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
        className={`inline-flex min-h-[44px] min-w-[44px] items-center justify-center gap-1.5 whitespace-nowrap rounded-lg border border-sage-300 bg-white px-2.5 py-2 text-sm font-medium text-navy-700 hover:bg-sage-50 ${NARROW_BUTTON_PADDING_CLASS}`}
      >
        {/* The word is the button's name. Below tablet width (in rem, so at
            large text too) it is screen-reader text and the icon shows
            alone; the title names it on a tap (TouchTitles). */}
        <Menu size={16} aria-hidden="true" /><span className={MORE_WORD_CLASS}>{label}</span>
      </button>
      {open && (
        <div
          ref={panelRef} id={panelId} role="group" aria-label={label} onKeyDown={onPanelKey}
          data-testid="more-menu-panel"
          className={`${BAR_PANEL_CLASS} ${MORE_PANEL_TOP_CLASS} max-h-[calc(100dvh-8rem)] overflow-y-auto rounded-xl border border-sage-200 bg-parchment-50 py-2 shadow-lg`}
        >
          {children(close)}
        </div>
      )}
    </div>
  )
}
