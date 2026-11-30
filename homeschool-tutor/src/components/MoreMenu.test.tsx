/**
 * The lesson top bar's More menu (MoreMenu.tsx): a labelled disclosure whose
 * rows each say what they are, which the keyboard can open, move through and
 * close. Its layout at real widths and text sizes is measured in Chromium
 * (see the pull request); jsdom evaluates no CSS.
 */
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import '../i18n'
import MoreMenu, { MORE_ITEM_ATTR, MORE_ITEM_CLASS } from './MoreMenu'
import ThemePicker from './ThemePicker'
import { BUBBLE_COLORS, CHAT_THEMES } from '../hooks/useChatTheme'

afterEach(() => { cleanup(); vi.restoreAllMocks() })

const row = (label: string, onClick = () => {}, hidden = false) => (
  <div style={hidden ? { display: 'none' } : undefined}>
    <button type="button" {...{ [MORE_ITEM_ATTR]: '' }} className={MORE_ITEM_CLASS} onClick={onClick}>{label}</button>
  </div>
)

function renderMenu(onLogOut = vi.fn()) {
  render(
    <div>
      <p>the lesson</p>
      <MoreMenu label="More">
        {(close) => (
          <>
            {row('Hidden row', () => {}, true)}
            {row('Background theme')}
            {row('Feedback')}
            {row('Log out', () => { close(); onLogOut() })}
          </>
        )}
      </MoreMenu>
    </div>,
  )
  return { button: screen.getByRole('button', { name: 'More' }), onLogOut }
}

// A pointer tap carries a click count; Enter and Space give 0.
const tap = (el: HTMLElement) => fireEvent.click(el, { detail: 1 })
const pressEnter = (el: HTMLElement) => fireEvent.click(el, { detail: 0 })

describe('MoreMenu', () => {
  it('is a button named by its own word, closed until tapped', () => {
    const { button } = renderMenu()
    expect(button.getAttribute('aria-expanded')).toBe('false')
    // The visible word is the name: no aria-label to override it.
    expect(button.hasAttribute('aria-label')).toBe(false)
    expect(button.getAttribute('title')).toBe('More')
    expect(screen.queryByRole('group', { name: 'More' })).toBeNull()
  })

  it('opens a labelled group of rows that say what they are', () => {
    const { button } = renderMenu()
    tap(button)
    expect(button.getAttribute('aria-expanded')).toBe('true')
    const panel = screen.getByRole('group', { name: 'More' })
    expect(button.getAttribute('aria-controls')).toBe(panel.id)
    for (const name of ['Background theme', 'Feedback', 'Log out']) {
      within(panel).getByRole('button', { name })
    }
  })

  it('closes on Escape and puts focus back on its button', () => {
    const { button } = renderMenu()
    tap(button)
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByRole('group', { name: 'More' })).toBeNull()
    expect(document.activeElement).toBe(button)
    expect(button.getAttribute('aria-expanded')).toBe('false')
  })

  it('opened from the keyboard, focuses the first row that is showing', () => {
    const { button } = renderMenu()
    pressEnter(button)
    // The hidden row (display:none, as a row hidden by the bar's width is)
    // is skipped; focusing it would do nothing and leave focus on More.
    expect(document.activeElement?.textContent).toBe('Background theme')
  })

  it('opened by a tap, leaves focus where the tap put it', () => {
    const { button } = renderMenu()
    button.focus()
    tap(button)
    expect(document.activeElement).toBe(button)
  })

  it('moves between showing rows with the arrow keys, Home and End, and wraps', () => {
    const { button } = renderMenu()
    pressEnter(button)
    const panel = screen.getByRole('group', { name: 'More' })
    const key = (k: string) => fireEvent.keyDown(document.activeElement!, { key: k })
    key('ArrowDown'); expect(document.activeElement?.textContent).toBe('Feedback')
    key('ArrowDown'); expect(document.activeElement?.textContent).toBe('Log out')
    key('ArrowDown'); expect(document.activeElement?.textContent).toBe('Background theme')
    key('ArrowUp'); expect(document.activeElement?.textContent).toBe('Log out')
    key('Home'); expect(document.activeElement?.textContent).toBe('Background theme')
    key('End'); expect(document.activeElement?.textContent).toBe('Log out')
    expect(panel.contains(document.activeElement)).toBe(true)
  })

  it('leaves the arrow keys alone inside something a row opened (the theme picker)', () => {
    render(
      <MoreMenu label="More">
        {() => (
          <>
            <ThemePicker theme={CHAT_THEMES[0]} onSelect={() => {}} bubble={BUBBLE_COLORS[0]} onSelectBubble={() => {}} label="Background theme" />
            {row('Feedback')}
          </>
        )}
      </MoreMenu>,
    )
    tap(screen.getByRole('button', { name: 'More' }))
    tap(screen.getByRole('button', { name: /^Background theme/ }))
    const swatch = within(screen.getByTestId('theme-menu')).getAllByRole('button')[1]
    swatch.focus()
    for (const key of ['ArrowDown', 'ArrowUp', 'Home', 'End']) {
      // fireEvent returns false when a handler called preventDefault.
      expect(fireEvent.keyDown(swatch, { key }), key).toBe(true)
      expect(document.activeElement, key).toBe(swatch)
    }
  })

  it('closes on a tap outside it, and stays open for a tap inside', () => {
    const { button } = renderMenu()
    tap(button)
    fireEvent.pointerDown(screen.getByRole('group', { name: 'More' }))
    expect(screen.getByRole('group', { name: 'More' })).toBeTruthy()
    fireEvent.pointerDown(screen.getByText('the lesson'))
    expect(screen.queryByRole('group', { name: 'More' })).toBeNull()
  })

  it('a row can close the menu and still do its job', () => {
    const { button, onLogOut } = renderMenu()
    tap(button)
    tap(screen.getByRole('button', { name: 'Log out' }))
    expect(onLogOut).toHaveBeenCalledTimes(1)
    expect(screen.queryByRole('group', { name: 'More' })).toBeNull()
  })

  it('gives every row and the button a 44px tap target', () => {
    const { button } = renderMenu()
    expect(button.className).toContain('min-h-[44px]')
    expect(button.className).toContain('min-w-[44px]')
    expect(MORE_ITEM_CLASS).toContain('min-h-[44px]')
    expect(MORE_ITEM_CLASS).toContain('w-full')
  })
})
