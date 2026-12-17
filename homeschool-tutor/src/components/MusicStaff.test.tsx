/**
 * The staff, the rhythm line and the keyboard are drawn from what the server
 * sends (homeschool-api/services/music_practice.py): a note's position in
 * steps above the clef's bottom line, note and rest values, a marked key.
 * jsdom lays nothing out, so these pin the geometry the SVG is built from, the
 * ledger lines a note reaches, that a missing note is shown as an empty space,
 * and that no figure's accessible name states the answer (a letter, a beat
 * count or a verdict). The real rendering is checked in Chromium by hand.
 */
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import i18n from '../i18n'
import MusicFigure from './MusicFigure'
import type { MusicFigure as Figure } from '../services/musicPracticeTypes'

beforeEach(async () => { await i18n.changeLanguage('en') })
afterEach(() => cleanup())

const staff = (clef: 'treble' | 'bass', position: number): Figure => ({ type: 'staff', clef, position })
const noteY = () => Number(document.querySelector('[data-testid="music-staff"] ellipse')!.getAttribute('cy'))
const ledgerCount = () => document.querySelectorAll('[data-testid="music-staff"] line[x1="88"]').length

describe('the staff', () => {
  it('puts a note on its line or space: one step is half a line gap, upward is higher', () => {
    const ys = [0, 1, 2, 8].map((p) => { cleanup(); render(<MusicFigure figure={staff('treble', p)} />); return noteY() })
    expect(ys).toEqual([80, 75, 70, 40])      // bottom line 80, five lines 10 apart
  })

  it('draws a ledger line for every even position the note reaches, and none inside the staff', () => {
    const count = (p: number) => { cleanup(); render(<MusicFigure figure={staff('treble', p)} />); return ledgerCount() }
    expect(count(0)).toBe(0)
    expect(count(8)).toBe(0)
    expect(count(-1)).toBe(0)     // the space under the bottom line
    expect(count(9)).toBe(0)      // the space above the top line
    expect(count(-2)).toBe(1)     // middle C
    expect(count(-3)).toBe(1)
    expect(count(-4)).toBe(2)
    expect(count(10)).toBe(1)
    expect(count(11)).toBe(1)
    expect(count(12)).toBe(2)
  })

  it('names the clef beside the picture in words, in both languages', async () => {
    render(<MusicFigure figure={staff('bass', 3)} />)
    expect(screen.getByText('Bass clef')).toBeTruthy()
    cleanup()
    await i18n.changeLanguage('es')
    render(<MusicFigure figure={staff('treble', 3)} />)
    expect(screen.getByText('Clave de sol')).toBeTruthy()
  })

  it('never states the note in its accessible name', () => {
    for (const p of [-2, 0, 3, 8, 10]) {
      cleanup()
      render(<MusicFigure figure={staff('treble', p)} />)
      const name = screen.getByTestId('music-staff').getAttribute('aria-label') ?? ''
      expect(name).toBe('One note on the treble clef staff')
      expect(name).not.toMatch(/\b([A-G]|do|re|mi|fa|sol|la|si|ledger)\b/)
    }
  })
})

describe('the rhythm line', () => {
  const item = (value: 'quarter' | 'half' | 'eighth', rest = false, missing = false) => ({ value, rest, missing })

  it('shows the time signature and every symbol, and names only how many symbols', () => {
    render(<MusicFigure figure={{ type: 'rhythm', time: '3/4', items: [item('quarter'), item('half')] }} />)
    const svg = screen.getByTestId('music-rhythm')
    expect(svg.getAttribute('aria-label')).toBe('A bar of 3/4 with 2 symbols')
    expect(svg.textContent).toContain('3')
    expect(svg.textContent).toContain('4')
    expect(svg.getAttribute('aria-label')).not.toMatch(/full|short|beat|add up/i)
  })

  it('shows the missing note as an empty dashed space and says so', () => {
    render(<MusicFigure figure={{ type: 'rhythm', time: '4/4', items: [item('quarter'), item('quarter', false, true)] }} />)
    expect(document.querySelectorAll('[data-missing]').length).toBe(1)
    expect(document.querySelector('[data-missing] rect')!.getAttribute('stroke-dasharray')).toBeTruthy()
    expect(screen.getByTestId('music-rhythm').getAttribute('aria-label')).toContain('an empty space at the end')
  })

  it('draws rests as shapes of their own', () => {
    render(<MusicFigure figure={{ type: 'rhythm', time: null, items: [item('quarter', true), item('eighth', true)] }} />)
    expect(document.querySelectorAll('[data-testid="music-rhythm"] ellipse').length).toBe(0)
  })

  it('is Spanish in Spanish', async () => {
    await i18n.changeLanguage('es')
    render(<MusicFigure figure={{ type: 'rhythm', time: '4/4', items: [item('quarter')] }} />)
    expect(screen.getByTestId('music-rhythm').getAttribute('aria-label')).toBe('Un compás de 4/4 con 1 símbolo')
  })

  it('scales with its box and sets no pixel width that could overflow a narrow screen', () => {
    render(<MusicFigure figure={{ type: 'rhythm', time: '4/4', items: Array.from({ length: 6 }, () => item('quarter')) }} />)
    const svg = screen.getByTestId('music-rhythm')
    expect(svg.getAttribute('viewBox')).toBeTruthy()
    expect(svg.getAttribute('class')).toContain('w-full')
    expect(svg.getAttribute('width')).toBeNull()
  })
})

describe('the keyboard', () => {
  it('marks exactly one white key with a fill, a heavier outline and a dot, and names no key', () => {
    render(<MusicFigure figure={{ type: 'keyboard', marked: 4 }} />)
    const marked = document.querySelectorAll('[data-marked]')
    expect(marked.length).toBe(1)
    expect(marked[0].getAttribute('stroke-width')).toBe('3')
    expect(document.querySelectorAll('[data-testid="music-keyboard"] circle').length).toBe(1)
    expect(document.querySelectorAll('[data-testid="music-keyboard"] rect').length).toBe(7 + 5)
    const name = screen.getByTestId('music-keyboard').getAttribute('aria-label') ?? ''
    expect(name).toBe('A keyboard with one key marked')
  })
})

describe('the sections of a form', () => {
  it('lists the sections in order, as text, by tap-free decoration', () => {
    render(<MusicFigure figure={{ type: 'sections', letters: ['A', 'B', 'A'] }} />)
    expect(screen.getByTestId('music-sections').getAttribute('aria-label')).toBe('Sections in order: A, B, A')
    expect(document.querySelector('[data-testid="music-sections"] button')).toBeNull()
  })
})
