/**
 * Instrument Practice (homeschool-api/services/instrument_practice.py). The
 * screen draws what the server sends and sends back only the keys played, in
 * order. These tests drive the REAL tone engine over a fake AudioContext and
 * assert the exact frequencies scheduled (nothing here can be listened to),
 * that every sound starts inside the tap, that a wrong key sounds as itself,
 * that nothing about timing is ever sent, that Your turn lights nothing,
 * that the no-sound fallback answers the same phrase by naming the keys, that
 * Bede's voice speaks only the server's lines, and the 44px targets as a class
 * contract (jsdom lays nothing out).
 */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import type { InstrumentKeyboard, InstrumentLesson, InstrumentTask } from '../services/instrumentPracticeTypes'
import { instrumentTransport } from '../services/practiceTransports'
import { __test, noteHz } from '../utils/toneEngine'
import InstrumentPractice, { spokenText } from './InstrumentPractice'

const fetchInstrumentLesson = vi.hoisted(() => vi.fn())
const answerInstrumentTask = vi.hoisted(() => vi.fn())
vi.mock('../services/api', () => ({ fetchInstrumentLesson, answerInstrumentTask }))

// ── A fake AudioContext that writes down what it is told ─────────────────────
class FakeParam { values: number[] = []; faded = 0; setValueAtTime(v: number) { this.values.push(v) } linearRampToValueAtTime() {} setTargetAtTime() { this.faded += 1 } cancelScheduledValues() {} }
class FakeNode { connect() {} disconnect() {} }
class FakeOsc extends FakeNode {
  type = ''; frequency = new FakeParam(); stopped = false; onended: (() => void) | null = null
  start() {} stop() { this.stopped = true }
}
class FakeGain extends FakeNode { gain = new FakeParam() }
class FakeContext {
  currentTime = 10; state = 'running'; destination = {}; oscillators: FakeOsc[] = []; gains: FakeGain[] = []
  resume() { return Promise.resolve() }
  createOscillator() { const o = new FakeOsc(); this.oscillators.push(o); return o }
  createGain() { const g = new FakeGain(); this.gains.push(g); return g }
}
let fake: FakeContext
const scheduled = () => fake.oscillators.map((o) => o.frequency.values[0])

const WHITE = ['C', 'D', 'E', 'F', 'G', 'A', 'B']
const keyboard = (black = false, octave = 4): InstrumentKeyboard => ({
  octave, black, labels: black ? 'c' : 'all',
  keys: [
    ...WHITE.flatMap((l) => {
      const out = [{ id: `${l}${octave}`, label: l, words: l, black: false }]
      if (black && 'CDFGA'.includes(l)) out.push({ id: `${l}#${octave}`, label: `${l}♯/x♭`, words: `${l} sharp or flat`, black: true })
      return out
    }),
  ],
})
const phraseFigure = { type: 'phrase' as const, clef: 'treble' as const, signature: null, notes: [{ position: -2, sign: '' as const }, { position: 0, sign: '' as const }, { position: 1, sign: '' as const }] }
const task = (guide?: string[], extra: Partial<InstrumentTask> = {}): InstrumentTask => ({
  kind: 'phrase', lines: [], question: 'Read the notes from left to right. Play each one on the keyboard.',
  figure: phraseFigure, keyboard: keyboard(), count: 3, ...(guide ? { guide } : {}), ...extra,
})
const lesson = (over: Partial<InstrumentLesson> = {}): InstrumentLesson => ({
  lesson_id: 'I1', level: '3', focus: 'keyboard', your_turn_tries: 2,
  watch: task(['C4', 'E4', 'F4'], { why: 'The keys, in order, are: C, E, F.' }),
  together: [task(['C4', 'D4', 'E4'])],
  your_turn: [task(), task(), task()],
  ...over,
})

const press = (id: string) => fireEvent.click(document.querySelector(`[data-key="${id}"]`) as HTMLElement)
const pad = (id: string) => fireEvent.click(document.querySelector(`[data-pad-key="${id}"]`) as HTMLElement)

const open = async (props: { onSpeak?: (t: string) => void; voice?: { stop: () => void; isSpeaking: () => boolean } } = {}) => {
  const onClose = vi.fn()
  render(<InstrumentPractice transport={instrumentTransport('tok', 'Sam')} onClose={onClose} {...props} />)
  await screen.findByTestId('instrument-question')
  return { onClose }
}
const toTogether = async () => {
  await open()
  fireEvent.click(screen.getByRole('button', { name: en.instrumentPractice.letsTry }))
}
const toYourTurn = async () => {
  await toTogether()
  for (const id of ['C4', 'D4', 'E4']) press(id)
  await screen.findByText(en.instrumentPractice.right, { selector: 'span' })
  fireEvent.click(screen.getByRole('button', { name: en.instrumentPractice.next }))
  answerInstrumentTask.mockClear()
  fake.oscillators.length = 0
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  fake = new FakeContext()
  __test.reset({ factory: () => fake as never, clock: () => 1000 })
  fetchInstrumentLesson.mockReset().mockResolvedValue(lesson())
  answerInstrumentTask.mockReset().mockResolvedValue({ understood: true, correct: true, recorded: true })
})
afterEach(() => { cleanup(); __test.reset() })

describe('Watch', () => {
  it('shows the keys in words, lights nothing until the phrase is played, and plays the exact pitches inside the tap', async () => {
    await open()
    expect(screen.getByTestId('instrument-why').textContent).toBe('The keys, in order, are: C, E, F.')
    expect(document.querySelectorAll('[data-lit]')).toHaveLength(0)
    fireEvent.click(screen.getByTestId('instrument-hear'))
    // Scheduled synchronously by the tap, one tone per key, in order.
    expect(scheduled()).toEqual([noteHz('C4'), noteHz('E4'), noteHz('F4')])
    expect(scheduled()[0]).toBeCloseTo(261.6256, 3)
    await waitFor(() => expect(document.querySelector('[data-key="C4"][data-lit]')).not.toBeNull())
  })

  it('keys are not playable in Watch', async () => {
    await open()
    expect((document.querySelector('[data-key="C4"]') as HTMLButtonElement).disabled).toBe(true)
  })

  it('with sound off the keys still light and nothing is scheduled', async () => {
    await open()
    fireEvent.click(screen.getByTestId('instrument-sound-toggle'))
    fireEvent.click(screen.getByTestId('instrument-hear'))
    expect(fake.oscillators).toHaveLength(0)
    await waitFor(() => expect(document.querySelector('[data-key="C4"][data-lit]')).not.toBeNull())
    expect(screen.getByTestId('instrument-no-sound').textContent).toBe(en.instrumentPractice.soundOffNotice)
  })
})

describe('Together', () => {
  it('lights the next key, sounds each key as itself, and a wrong key sounds but is not taken', async () => {
    await toTogether()
    expect(document.querySelector('[data-key="C4"][data-lit]')).not.toBeNull()
    press('G4') // wrong: it sounds as G4, and is named plainly
    expect(scheduled()).toEqual([noteHz('G4')])
    expect(screen.getByTestId('instrument-guide-miss').textContent).toBe('That was G. Play the key with the dot.')
    expect(answerInstrumentTask).not.toHaveBeenCalled()
    press('C4'); press('D4')
    expect(document.querySelector('[data-key="E4"][data-lit]')).not.toBeNull()
    press('E4')
    await waitFor(() => expect(answerInstrumentTask).toHaveBeenCalledTimes(1))
    expect(scheduled()).toEqual([noteHz('G4'), noteHz('C4'), noteHz('D4'), noteHz('E4')])
  })
})

describe('Your turn', () => {
  it('lights nothing, sends only the keys in order, and nothing about time', async () => {
    await toYourTurn()
    expect(document.querySelectorAll('[data-lit]')).toHaveLength(0)
    expect(screen.queryByTestId('instrument-hear')).toBeNull()
    for (const id of ['C4', 'E4', 'F4']) press(id)
    await waitFor(() => expect(answerInstrumentTask).toHaveBeenCalledTimes(1))
    expect(answerInstrumentTask).toHaveBeenCalledWith('tok', 'Sam', 'I1', 'your_turn', 0, ['C4', 'E4', 'F4'])
    expect(answerInstrumentTask.mock.calls[0]).toHaveLength(6)
  })

  it('a first miss names what was played and asks for one more try, never "wrong"', async () => {
    await toYourTurn()
    answerInstrumentTask.mockResolvedValueOnce({ understood: true, correct: false, tries_left: 1 })
    for (const id of ['C4', 'D4', 'F4']) press(id)
    await screen.findByText(/You played: C, D, F\./)
    const text = document.body.textContent ?? ''
    expect(text).toContain(en.instrumentPractice.again)
    expect(text).not.toMatch(/wrong|too slow|too fast|off the beat|score|%/i)
    // The phrase can be played again from the start.
    for (const id of ['C4', 'E4', 'F4']) press(id)
    await waitFor(() => expect(answerInstrumentTask).toHaveBeenCalledTimes(2))
  })

  it('the second miss shows the keys lit and says them in words', async () => {
    await toYourTurn()
    answerInstrumentTask.mockResolvedValueOnce({ understood: true, correct: false, reveal: { keys: ['C4', 'E4', 'F4'], why: 'The keys, in order, are: C, E, F.' } })
    for (const id of ['D4', 'D4', 'D4']) press(id)
    await screen.findByTestId('instrument-why')
    for (const id of ['C4', 'E4', 'F4']) expect(document.querySelector(`[data-key="${id}"][data-lit]`)).not.toBeNull()
    expect(screen.getByRole('button', { name: en.instrumentPractice.next })).toBeTruthy()
  })

  it('a check that fails is not counted and can be played again', async () => {
    await toYourTurn()
    answerInstrumentTask.mockRejectedValueOnce(new Error('x'))
    for (const id of ['C4', 'E4', 'F4']) press(id)
    await screen.findByRole('alert')
    for (const id of ['C4', 'E4', 'F4']) press(id)
    await waitFor(() => expect(answerInstrumentTask).toHaveBeenCalledTimes(2))
  })

  it('start over clears the keys played so far', async () => {
    await toYourTurn()
    press('C4'); press('D4')
    fireEvent.click(screen.getByRole('button', { name: en.instrumentPractice.startOver }))
    expect(screen.getByTestId('instrument-played').textContent).toBe('')
    expect(answerInstrumentTask).not.toHaveBeenCalled()
  })
})

describe('with no sound', () => {
  it('a screen that cannot make tones says so and answers the same phrase by naming the keys', async () => {
    __test.reset() // the default factory: jsdom has no AudioContext
    await open()
    fireEvent.click(screen.getByRole('button', { name: en.instrumentPractice.letsTry }))
    expect(screen.getByTestId('instrument-no-sound').textContent).toBe(en.instrumentPractice.soundUnsupported)
    expect(screen.getByTestId('instrument-pad')).toBeTruthy()
    for (const id of ['C4', 'D4', 'E4']) pad(id)
    await waitFor(() => expect(answerInstrumentTask).toHaveBeenCalledWith('tok', 'Sam', 'I1', 'together', 0, ['C4', 'D4', 'E4']))
    expect(fake.oscillators).toHaveLength(0)
  })

  it('muting stops what is sounding and keeps every key answerable', async () => {
    await toYourTurn()
    press('C4')
    expect(fake.oscillators).toHaveLength(1)
    fireEvent.click(screen.getByTestId('instrument-sound-toggle'))
    expect(fake.oscillators[0].stopped).toBe(true)
    press('E4')
    expect(fake.oscillators).toHaveLength(1) // muted: no new tone
    expect(screen.getByTestId('instrument-pad')).toBeTruthy()
  })
})

describe('grades 9-12', () => {
  const upper = (): InstrumentLesson => lesson({
    level: '9',
    watch: task(['F#4', 'G4', 'A4'], { keyboard: keyboard(true), why: 'x' }),
    together: [task(['C4', 'D4', 'E4'], { keyboard: keyboard(true) })],
    your_turn: [0, 1, 2].map(() => task(undefined, { keyboard: keyboard(true) })),
  })

  it('draws the black keys, plays one as its own pitch, and offers the name row for them', async () => {
    fetchInstrumentLesson.mockResolvedValue(upper())
    await toYourTurn()
    expect(document.querySelector('[data-key="C#4"]')).not.toBeNull()
    expect(screen.getByTestId('instrument-pad')).toBeTruthy()
    press('C#4')
    expect(scheduled().at(-1)).toBeCloseTo(277.1826, 3)
    pad('F#4')
    expect(scheduled().at(-1)).toBeCloseTo(369.9944, 3)
  })
})

describe("Bede's voice and the tone engine", () => {
  it('a key press stops Bede first through the registered voice guard', async () => {
    const stop = vi.fn()
    await open({ voice: { stop, isSpeaking: () => false } })
    fireEvent.click(screen.getByTestId('instrument-hear'))
    expect(stop).toHaveBeenCalled()
    stop.mockClear()
    fireEvent.click(screen.getByRole('button', { name: en.instrumentPractice.letsTry }))
    press('C4')
    expect(stop).toHaveBeenCalled()
  })

  it('it never plays over Bede while the voice is still going', async () => {
    await open({ voice: { stop: vi.fn(), isSpeaking: () => true } })
    fireEvent.click(screen.getByTestId('instrument-hear'))
    await new Promise((r) => setTimeout(r, 10))
    expect(fake.oscillators).toHaveLength(0)
  })

  it('closing the screen ends every tone and only the round’s own lines are spoken', async () => {
    const onSpeak = vi.fn()
    await open({ onSpeak })
    expect(onSpeak).toHaveBeenCalledWith(spokenText(lesson().watch))
    fireEvent.click(screen.getByTestId('instrument-hear'))
    fireEvent.click(screen.getByRole('button', { name: en.instrumentPractice.letsTry }))
    press('C4') // a single key's tone is not part of any phrase
    expect(fake.oscillators.length).toBeGreaterThan(3)
    // The last tone (gain nodes: the master first, then one per tone) is still sounding.
    expect(fake.gains.at(-1)?.gain.faded).toBe(0)
    cleanup()
    expect(fake.gains.slice(1).every((g) => g.gain.faded > 0)).toBe(true)
    for (const [arg] of onSpeak.mock.calls) expect(arg).not.toMatch(/\bC4\b|played/)
  })
})

describe('layout contract and copy', () => {
  it('every target is at least 44px at the default size (class contract) and keys scale with the box', async () => {
    fetchInstrumentLesson.mockResolvedValue(lesson({ level: '9', your_turn: [0, 1, 2].map(() => task(undefined, { keyboard: keyboard(true) })) }))
    await toYourTurn()
    const targets = [
      ...document.querySelectorAll('[data-key]:not([style])'), ...document.querySelectorAll('[data-pad-key]'),
      screen.getByTestId('instrument-sound-toggle'),
    ]
    expect(targets.length).toBeGreaterThan(10)
    for (const el of targets) expect(el.className, el.getAttribute('data-key') ?? '').toMatch(/min-h-14/)
    // A black key is as wide as a target at the default size.
    const blacks = document.querySelectorAll('[data-key][style]')
    expect(blacks.length).toBe(5)
    for (const el of blacks) expect(el.className).toMatch(/min-w-11/)
    // No dragging anywhere.
    expect(document.querySelectorAll('[draggable="true"]')).toHaveLength(0)
  })

  it('a key is named for itself, never for the phrase, and the staff says only how many notes', async () => {
    await toYourTurn()
    expect(screen.getByTestId('phrase-staff').getAttribute('aria-label')).toBe('A phrase of 3 notes on the treble clef staff')
    for (const k of document.querySelectorAll('[data-key]')) expect(k.getAttribute('aria-label')).toMatch(/^[A-G]$/)
  })

  it('both languages carry every key', () => {
    const keys = (o: unknown, p = ''): string[] => Object.entries(o as object).flatMap(([k, v]) =>
      typeof v === 'object' ? keys(v, `${p}${k}.`) : [`${p}${k}`])
    expect(keys(es.instrumentPractice).sort()).toEqual(keys(en.instrumentPractice).sort())
  })
})
