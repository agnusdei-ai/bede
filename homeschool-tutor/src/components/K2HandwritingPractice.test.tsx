/**
 * Letter Time (docs/K2_PRACTICE.md §5.2): Watch, Together, Your turn for
 * letter formation.
 *
 * What these pin: the round can be finished by taps alone; Bede says how
 * each stroke goes in fixed words; the model hides in "Your turn" until the
 * child asks for it or says they wrote it; ink lands exactly under the
 * contact point; nothing the child writes is checked or sent (the only
 * request after the lesson carries the lesson id and a count); and the
 * writing space is sized in rem, never in fixed pixels.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import type { HandwritingItem, HandwritingLesson, HandwritingPracticeTransport } from '../services/k2HandwritingTypes'
import { DEFAULT_HANDWRITING_SCRIPT, HANDWRITING_SCRIPTS } from '../types'
import K2HandwritingPractice, { LetterSheet, howToWrite, strokeText, watchText } from './K2HandwritingPractice'
import { canvasPoint } from './HandwritingCanvas'

const t = i18n.t.bind(i18n)

function letter(char: string, prompt: HandwritingItem['prompt']['key'] = 'letter'): HandwritingItem {
  return {
    text: char,
    prompt: { key: prompt, args: { text: char } },
    view: [-40, -18, 130, 186],
    glyphs: [{
      char, x: 0, advance: 50,
      strokes: [
        { d: 'M 0 0 L 0 92 C 0 99 4 102 13 95', start: [0, 0], heading: [0, 1],
          say: { start: 'top', moves: ['down', 'flick'] } },
        { d: 'M 0 50 L 26 50', start: [0, 50], heading: [1, 0], say: { start: 'middle', moves: ['across'] } },
      ],
    }],
  }
}

const LESSON: HandwritingLesson = {
  lesson_id: 'K-0-42-20261130-1-abc', area: 'handwriting', level: 'K', script: 'pre_cursive',
  lines: { top: 0, middle: 50, base: 100, descender: 150 },
  watch: letter('t'),
  together: [{ ...letter('l'), phase: 'together', index: 0 }, { ...letter('i'), phase: 'together', index: 1 }],
  your_turn: [0, 1, 2].map((i) => ({ ...letter('tlf'[i]), phase: 'your_turn' as const, index: i })),
}

function transport(overrides: Partial<HandwritingPracticeTransport> = {}) {
  return {
    load: vi.fn(async () => LESSON),
    finish: vi.fn(async () => ({ recorded: true })),
    ...overrides,
  }
}

beforeEach(() => { i18n.changeLanguage('en') })
afterEach(() => { cleanup(); vi.restoreAllMocks() })

describe('the words Bede says', () => {
  it('describes each stroke in fixed words: where it starts, then each move', () => {
    const [first, second] = LESSON.watch.glyphs[0].strokes
    expect(strokeText(t, first, true)).toBe('Start at the top line, pull straight down, then flick up at the end.')
    expect(strokeText(t, second, false)).toBe('Lift your pencil. Start at the middle line, slide across.')
    expect(watchText(t, LESSON.watch)).toBe(
      'Watch me write the letter t. Start at the top line, pull straight down, then flick up at the end. '
      + 'Lift your pencil. Start at the middle line, slide across.')
  })

  it('names each letter in turn when an item has more than one', () => {
    const two: HandwritingItem = {
      ...letter('t', 'letters'), text: 'tl', prompt: { key: 'letters', args: { text: 't, l' } },
      glyphs: [letter('t').glyphs[0], { ...letter('l').glyphs[0], x: 66 }],
    }
    expect(howToWrite(t, two)).toMatch(/^Now t: Start at the top line.* Now l: Start at the top line/)
  })

  it('has a phrase for every start and every move, in both languages, with the same keys', () => {
    const keys = (o: Record<string, unknown>) => Object.keys(o).sort()
    expect(keys(es.k2Handwriting)).toEqual(keys(en.k2Handwriting))
    for (const part of ['start', 'move', 'prompt', 'watch', 'lead'] as const) {
      expect(keys(es.k2Handwriting[part])).toEqual(keys(en.k2Handwriting[part]))
    }
    i18n.changeLanguage('es')
    expect(strokeText(t, LESSON.watch.glyphs[0].strokes[0], true))
      .toBe('Empieza en la línea de arriba, baja derecho, luego termina con una colita hacia arriba.')
  })

  it('the card and the screen carry one name, in each language', () => {
    expect(en.k2Handwriting.title).toBe('Letter Time')
    expect(es.k2Handwriting.title).toBe('Hora de las Letras')
    for (const loc of [en, es]) {
      expect(loc.k2Handwriting.open).toContain(loc.k2Handwriting.title)
      expect(loc.k2Handwriting.finished).toContain(loc.k2Handwriting.title)
    }
  })

  it('never says a letter was right, wrong, good or neat: nothing judges the writing', () => {
    const words = JSON.stringify([en.k2Handwriting, es.k2Handwriting]).toLowerCase()
    // Judgment phrases, not bare words: "to the right" is a direction.
    for (const judged of ['wrong', "that's right", 'that’s right', 'correct', 'neat', 'messy', 'good job',
      'great job', 'well done', 'perfect', 'score', 'bien hecho', 'correcto', 'perfecto', 'muy bien']) {
      expect(words, judged).not.toContain(judged)
    }
  })
})

describe('the round', () => {
  it('runs Watch, Together, Your turn by taps alone and reports only that it was finished', async () => {
    const spoken: string[] = []
    const finish = vi.fn(async (_id: string, _written: number) => ({ recorded: true }))
    const tr = transport({ finish })
    render(<K2HandwritingPractice transport={tr} onClose={vi.fn()} onSpeak={(s) => spoken.push(s)} />)
    expect(await screen.findByRole('dialog', { name: 'Letter Time' })).toBeTruthy()
    // Watch: Bede says how the letter is made, stroke by stroke.
    await waitFor(() => expect(spoken[0]).toBe(watchText(t, LESSON.watch)))
    expect(screen.getByTestId('handwriting-how').textContent).toBe(howToWrite(t, LESSON.watch))
    expect(screen.getByTestId('letter-model').hasAttribute('data-shown')).toBe(true)
    fireEvent.click(await screen.findByRole('button', { name: 'Let’s try one' }))

    // Together: the faint copy has a numbered start dot per stroke.
    for (const item of LESSON.together) {
      expect(screen.getByTestId('handwriting-line').textContent).toBe(`Write the letter ${item.text}.`)
      expect(document.querySelectorAll('[data-start]').length).toBe(item.glyphs[0].strokes.length)
      expect(spoken.at(-1)).toBe(`Write the letter ${item.text}. Start at dot 1 and follow the arrow.`)
      fireEvent.click(screen.getByRole('button', { name: 'I traced it' }))
    }

    // Your turn: the model is hidden until the child says they wrote it.
    for (const _item of LESSON.your_turn) {
      expect(screen.getByTestId('letter-model').hasAttribute('data-shown')).toBe(false)
      expect(document.querySelectorAll('[data-start]').length).toBe(0)
      fireEvent.click(screen.getByRole('button', { name: 'I wrote it' }))
      expect(screen.getByTestId('letter-model').hasAttribute('data-shown')).toBe(true)
      expect(screen.getByTestId('handwriting-compare').textContent).toBe(en.k2Handwriting.compare)
      expect(spoken.at(-1)).toBe(en.k2Handwriting.compare)
      fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    }
    expect(await screen.findByText('You finished Letter Time!')).toBeTruthy()
    // One request after the lesson, carrying the lesson id and a count: no
    // drawing, no stroke, no picture, nothing the child wrote.
    expect(finish).toHaveBeenCalledTimes(1)
    expect(finish.mock.calls[0]).toEqual([LESSON.lesson_id, 3])
  })

  it('"Show me again" says the strokes again and shows the model, then hides it in Your turn', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    const spoken: string[] = []
    render(<K2HandwritingPractice transport={transport()} onClose={vi.fn()} onSpeak={(s) => spoken.push(s)} />)
    await screen.findByRole('dialog', { name: 'Letter Time' })
    fireEvent.click(await screen.findByRole('button', { name: 'Let’s try one' }))
    fireEvent.click(screen.getByRole('button', { name: 'I traced it' }))
    fireEvent.click(screen.getByRole('button', { name: 'I traced it' }))
    expect(screen.getByTestId('letter-model').hasAttribute('data-shown')).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Show me again' }))
    expect(spoken.at(-1)).toBe(howToWrite(t, LESSON.your_turn[0]))
    expect(screen.getByTestId('letter-model').hasAttribute('data-shown')).toBe(true)
    await act(async () => { vi.advanceTimersByTime(4000) })
    expect(screen.getByTestId('letter-model').hasAttribute('data-shown')).toBe(false)
    vi.useRealTimers()
  })

  it('a failed "finished" report never stops the child, and is tried once more', async () => {
    const finish = vi.fn().mockRejectedValue(new TypeError('Load failed'))
    render(<K2HandwritingPractice transport={transport({ finish })} onClose={vi.fn()} />)
    await screen.findByRole('dialog', { name: 'Letter Time' })
    fireEvent.click(await screen.findByRole('button', { name: 'Let’s try one' }))
    for (let i = 0; i < 2; i += 1) fireEvent.click(screen.getByRole('button', { name: 'I traced it' }))
    for (let i = 0; i < 3; i += 1) {
      fireEvent.click(screen.getByRole('button', { name: 'I wrote it' }))
      fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    }
    expect(await screen.findByText('You finished Letter Time!')).toBeTruthy()
    await waitFor(() => expect(finish).toHaveBeenCalledTimes(2))
  })

  it('the voice check settling (null, then false) never swaps the lesson on screen', async () => {
    // The chat passes canSpeak null while it asks whether Bede's voice is up,
    // then true or false. Nothing in Letter Time needs sound, so the lesson
    // loaded first stays; a second load would replace what the child sees.
    const second: HandwritingLesson = { ...LESSON, lesson_id: 'other', watch: letter('z') }
    const load = vi.fn().mockResolvedValueOnce(LESSON).mockResolvedValue(second)
    const tr = transport({ load })
    const { rerender } = render(<K2HandwritingPractice transport={tr} onClose={vi.fn()} canSpeak={null} />)
    await screen.findByRole('button', { name: 'Let’s try one' })
    fireEvent.click(screen.getByRole('button', { name: 'Let’s try one' }))
    rerender(<K2HandwritingPractice transport={tr} onClose={vi.fn()} canSpeak={false} />)
    rerender(<K2HandwritingPractice transport={tr} onClose={vi.fn()} canSpeak />)
    await act(async () => { await Promise.resolve() })
    expect(load).toHaveBeenCalledTimes(1)
    // Still the same lesson, still on the Together step the child reached.
    expect(screen.getByTestId('handwriting-line').textContent).toBe('Write the letter l.')
  })

  it('a load failure offers Try again', async () => {
    const load = vi.fn().mockRejectedValueOnce(new Error('no')).mockResolvedValue(LESSON)
    render(<K2HandwritingPractice transport={transport({ load })} onClose={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: 'Try again' }))
    expect(await screen.findByRole('button', { name: 'Let’s try one' })).toBeTruthy()
  })
})

describe('the writing space', () => {
  it('puts ink exactly under the contact point, whatever size the space is drawn at', () => {
    // A sheet 130 x 186 units, drawn at 3 pixels a unit, shown at half size.
    const rect = { left: 10, top: 20, width: 195, height: 279 }
    const size = { width: 390, height: 558 }
    expect(canvasPoint(10 + 97.5, 20 + 139.5, rect, size)).toEqual({ x: 195, y: 279 })
    expect(canvasPoint(10, 20, rect, size)).toEqual({ x: 0, y: 0 })
    // The page's own default is unchanged.
    expect(canvasPoint(0, 0, { left: 0, top: 0, width: 816, height: 1056 })).toEqual({ x: 0, y: 0 })
  })

  it('draws the child’s ink through the real pointer handlers, and only on the device', () => {
    const lineTo = vi.fn()
    const ctx = { beginPath: vi.fn(), moveTo: vi.fn(), lineTo, stroke: vi.fn() }
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(ctx as unknown as CanvasRenderingContext2D)
    const fetchSpy = vi.fn()
    vi.stubGlobal('fetch', fetchSpy)
    render(<LetterSheet item={LESSON.your_turn[0]} mode="write" playKey={0} label="How t is written" />)
    const canvas = screen.getByTestId('letter-ink') as HTMLCanvasElement
    expect([canvas.width, canvas.height]).toEqual([390, 558])
    vi.spyOn(canvas, 'getBoundingClientRect').mockReturnValue(
      { left: 0, top: 0, width: 195, height: 279, right: 195, bottom: 279, x: 0, y: 0, toJSON: () => ({}) })
    fireEvent.pointerDown(canvas, { clientX: 50, clientY: 60, pointerId: 1 })
    fireEvent.pointerMove(canvas, { clientX: 60, clientY: 80, pointerId: 1 })
    fireEvent.pointerUp(canvas, { pointerId: 1 })
    fireEvent.pointerMove(canvas, { clientX: 90, clientY: 90, pointerId: 1 })
    expect(ctx.moveTo).toHaveBeenCalledWith(100, 120)
    expect(lineTo).toHaveBeenLastCalledWith(120, 160)
    // Nothing the child drew went anywhere.
    expect(fetchSpy).not.toHaveBeenCalled()
    vi.unstubAllGlobals()
  })

  it('moves the pen dot over the letter being drawn, not over the first one', () => {
    // A two-letter item: the second glyph sits 66 units to the right. The pen
    // reads each point in its glyph's own space, so its x must include the
    // glyph's offset. jsdom cannot measure a path, so the measuring calls and
    // the frame clock are supplied here.
    const proto = SVGElement.prototype as unknown as Record<string, unknown>
    proto.getTotalLength = () => 100
    proto.getPointAtLength = (l: number) => ({ x: 10, y: l })
    const frames: FrameRequestCallback[] = []
    vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => { frames.push(cb); return frames.length })
    vi.stubGlobal('cancelAnimationFrame', () => {})
    vi.spyOn(performance, 'now').mockReturnValue(0)
    try {
      const two: HandwritingItem = {
        ...letter('l'), text: 'li',
        glyphs: [
          { char: 'l', x: 0, advance: 0, strokes: [letter('l').glyphs[0].strokes[1]] },
          { char: 'i', x: 66, advance: 0, strokes: [letter('i').glyphs[0].strokes[1]] },
        ],
      }
      render(<LetterSheet item={two} mode="watch" playKey={0} label="How li is written" />)
      const pen = document.querySelector('[data-testid=letter-model] circle')!
      // Each stroke takes 900 ms (100 units), after a 900 ms start and with
      // a 350 ms pause: the first is half drawn at 1350, the second at 2600.
      act(() => { frames.shift()!(1350) })
      expect(pen.getAttribute('cx')).toBe('10')
      act(() => { frames.shift()!(2600) })
      expect(pen.getAttribute('cx')).toBe('76')
      expect(pen.getAttribute('cy')).toBe('50')
    } finally {
      delete proto.getTotalLength
      delete proto.getPointAtLength
      vi.unstubAllGlobals()
    }
  })

  it('is sized in rem and never by a fixed pixel width', () => {
    render(<LetterSheet item={LESSON.watch} mode="watch" playKey={0} label="How t is written" />)
    const sheet = screen.getByTestId('letter-sheet')
    expect(sheet.style.width).toMatch(/^min\(100%, [\d.]+rem\)$/)
    expect(sheet.style.aspectRatio).toBe('130 / 186')
    const src = readFileSync(resolve(__dirname, 'K2HandwritingPractice.tsx'), 'utf8')
    // No viewport breakpoints and no fixed pixel sizes in the round.
    expect(src).not.toMatch(/\b(sm|md|lg|xl):/)
    expect(src).not.toMatch(/\b(w|h|min-h|min-w)-\[\d+px\]/)
    // Every button is at least the practice target size (rem-based classes).
    expect(src).toMatch(/const SECONDARY = 'min-h-16 min-w-16/)
  })
})

describe('the style setting', () => {
  it('offers the three styles the backend keeps, pre-cursive first and by default', () => {
    const py = readFileSync(resolve(__dirname, '../../../homeschool-api/models/schemas.py'), 'utf8')
    const m = py.match(/HANDWRITING_SCRIPTS = \(([^)]*)\)/)!
    expect(m[1].split(',').map((x) => x.trim().replace(/"/g, '')).filter(Boolean)).toEqual([...HANDWRITING_SCRIPTS])
    expect(HANDWRITING_SCRIPTS).toEqual(['pre_cursive', 'ball_and_stick', 'continuous_stroke'])
    expect(DEFAULT_HANDWRITING_SCRIPT).toBe('pre_cursive')
  })
})
