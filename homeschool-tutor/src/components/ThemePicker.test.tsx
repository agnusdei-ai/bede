import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import ThemePicker, { MENU_GUTTER } from './ThemePicker'
import { BUBBLE_COLORS, CHAT_THEMES } from '../hooks/useChatTheme'

afterEach(() => { cleanup(); vi.restoreAllMocks() })

describe('ThemePicker', () => {
  it('opens fully on screen on a phone when the button sits near the left', () => {
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 375 })
    Object.defineProperty(window, 'innerHeight', { configurable: true, value: 667 })
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue(
      { left: 130, right: 160, top: 50, bottom: 90, width: 30, height: 40, x: 130, y: 50, toJSON: () => ({}) } as DOMRect,
    )
    render(<ThemePicker theme={CHAT_THEMES[0]} onSelect={() => {}} bubble={BUBBLE_COLORS[0]} onSelectBubble={() => {}} />)
    fireEvent.click(screen.getByRole('button', { expanded: false }))
    const menu = screen.getByTestId('theme-menu')
    expect(menu.className).toContain('fixed')
    expect(parseFloat(menu.style.left)).toBeGreaterThanOrEqual(MENU_GUTTER)
    expect(parseFloat(menu.style.left) + parseFloat(menu.style.width)).toBeLessThanOrEqual(375 - MENU_GUTTER)
  })

  it('closes when the page scrolls, so it never drifts from its button', () => {
    render(<ThemePicker theme={CHAT_THEMES[0]} onSelect={() => {}} bubble={BUBBLE_COLORS[0]} onSelectBubble={() => {}} />)
    fireEvent.click(screen.getByRole('button', { expanded: false }))
    expect(screen.getByTestId('theme-menu')).toBeTruthy()
    fireEvent.scroll(window)
    expect(screen.queryByTestId('theme-menu')).toBeNull()
  })

  it('as a row in a menu, shows its name and keeps it as the start of its accessible name', () => {
    render(<ThemePicker theme={CHAT_THEMES[0]} onSelect={() => {}} bubble={BUBBLE_COLORS[0]} onSelectBubble={() => {}} label="Background theme" />)
    const row = screen.getByRole('button', { expanded: false })
    expect(row.textContent).toBe('Background theme')
    expect(row.getAttribute('aria-label')?.startsWith('Background theme')).toBe(true)
    expect(row.className).toContain('min-h-[44px]')
    expect(row.hasAttribute('data-more-item')).toBe(true)
  })

  it('names its button and its swatches in the reader\'s language, not hardcoded English', () => {
    const src = readFileSync(resolve(__dirname, 'ThemePicker.tsx'), 'utf8')
    expect(src).not.toMatch(/aria-label=\{`[A-Z]/)
    expect(src).not.toMatch(/>\s*(Background|Your bubble)\s*</)
  })

  it('in a Spanish session, names no theme or bubble color in English', async () => {
    await i18n.changeLanguage('es')
    try {
      render(<ThemePicker theme={CHAT_THEMES[0]} onSelect={() => {}} bubble={BUBBLE_COLORS[0]} onSelectBubble={() => {}} label="Tema de fondo" />)
      fireEvent.click(screen.getByRole('button', { expanded: false }))
      const english = [...CHAT_THEMES.map((c) => c.name), ...BUBBLE_COLORS.map((b) => b.name)]
      const named = [...document.querySelectorAll('[aria-label], [title]')]
        .flatMap((el) => [el.getAttribute('aria-label'), el.getAttribute('title')])
        .filter((v): v is string => !!v)
      // Each row's own text: the menu's textContent runs the names together
      // ("…de RíoTwilight"), where a word boundary never matches.
      const shown = [...screen.getByTestId('theme-menu').querySelectorAll('button')]
        .map((el) => el.textContent ?? '').join(' | ')
      // Every theme and every bubble color is actually rendered and checked.
      expect(named.filter((v) => v.startsWith('Color de burbuja')).length).toBe(BUBBLE_COLORS.length)
      for (const word of english) {
        for (const v of named) expect(v, `"${word}" in "${v}"`).not.toMatch(new RegExp(`\\b${word}\\b`))
        expect(shown, word).not.toMatch(new RegExp(`\\b${word}\\b`))
      }
      expect(named).toContain('Tema de fondo, actualmente Pradera')
    } finally {
      await i18n.changeLanguage('en')
    }
  })

  it('stays open while its own list is scrolled on a short screen', () => {
    render(<ThemePicker theme={CHAT_THEMES[0]} onSelect={() => {}} bubble={BUBBLE_COLORS[0]} onSelectBubble={() => {}} />)
    fireEvent.click(screen.getByRole('button', { expanded: false }))
    fireEvent.scroll(screen.getByTestId('theme-menu'))
    expect(screen.getByTestId('theme-menu')).toBeTruthy()
  })
})
