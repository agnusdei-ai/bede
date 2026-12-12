/**
 * Ear Training, grades 3-12 (homeschool-api/services/ear_training.py). The
 * screen asks the tone engine to play what the server sends, from the child's
 * own tap, and asks the server whether a tap is right. These tests pin that
 * nothing plays until a tap, that exactly the planned tones are handed to the
 * engine (replayable without limit), that a device with no sound, or one the
 * child would rather not listen on, gets the same question written down with
 * the same choices, that Watch shows its answer while the other steps do not,
 * that only choice ids are sent, that no score, count or rating of hearing
 * appears and the screen never says "wrong", that the finished round is
 * reported once and carries nothing about any answer, that the engine is
 * stopped when the screen goes, and that both languages carry every key.
 * The audio itself is not heard here (jsdom has none): what is checked is
 * exactly which notes, lengths and gaps the screen is asking for.
 */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import type { EarLesson, EarTask, EarTrainingTransport } from '../services/earTrainingTypes'

const engine = vi.hoisted(() => ({
  playSequence: vi.fn(), stopAllTones: vi.fn(), setVoiceGuard: vi.fn(), toneSupported: vi.fn(() => true),
}))
vi.mock('../utils/toneEngine', async (importOriginal) => ({ ...(await importOriginal<object>()), ...engine }))

import EarTraining, { spokenText, stepsFor } from './EarTraining'

const CHOICES = [{ id: 'first', words: 'The first one' }, { id: 'second', words: 'The second one' }]
const task = (over: Partial<EarTask> = {}): EarTask => ({
  kind: 'higher_lower', lines: ['You will hear two sounds, one after the other. Press Play as many times as you like.'],
  question: 'Which sound was higher, the first or the second?',
  tones: [{ note: 'C4', ms: 600, gap_ms: 350 }, { note: 'G4', ms: 600, gap_ms: 0 }],
  written: { question: 'Look at the two notes. Which one is higher, the first or the second?',
    figure: { type: 'notes', clef: 'treble', positions: [-2, 2] } },
  choices: CHOICES, ...over,
})
const lesson = (): EarLesson => ({
  lesson_id: 'E1', level: '3', your_turn_tries: 2,
  watch: { ...task(), answer: 'second', why: 'The second sound was higher. The first was C and the second was G.' },
  together: [task()],
  your_turn: [0, 1, 2].map(() => task()),
})

const load = vi.fn()
const answer = vi.fn()
const finish = vi.fn()
const transport = (): EarTrainingTransport => ({ load, answer, finish })

const open = async (onSpeak: ((t: string) => void) | undefined = vi.fn(), voice?: { stop: () => void; isSpeaking: () => boolean }) => {
  const onClose = vi.fn()
  const view = render(<EarTraining transport={transport()} onClose={onClose} onSpeak={onSpeak} voice={voice} />)
  await screen.findByTestId('ear-question')
  return { onClose, view }
}

const toYourTurn = async () => {
  fireEvent.click(screen.getByRole('button', { name: /let’s try one/i }))
  fireEvent.click(await screen.findByRole('button', { name: /the first one/i }))
  await screen.findByText(/yes, that’s it/i)
  fireEvent.click(screen.getByRole('button', { name: /^next$/i }))
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  load.mockReset().mockResolvedValue(lesson())
  answer.mockReset().mockResolvedValue({ understood: true, correct: true })
  finish.mockReset().mockResolvedValue(undefined)
  engine.playSequence.mockReset().mockResolvedValue({ ok: true, status: 'finished' })
  engine.stopAllTones.mockReset()
  engine.setVoiceGuard.mockReset()
  engine.toneSupported.mockReset().mockReturnValue(true)
})
afterEach(() => cleanup())

describe('Ear Training', () => {
  it('plays nothing until the child taps Listen', async () => {
    await open()
    expect(engine.playSequence).not.toHaveBeenCalled()
  })

  it('hands the engine exactly the planned tones, and Listen can be pressed as often as the child likes', async () => {
    await open()
    const play = screen.getByTestId('ear-play')
    expect(play.getAttribute('aria-label')).toBe('Play the sounds')
    for (let i = 0; i < 5; i += 1) fireEvent.click(screen.getByTestId('ear-play'))
    expect(engine.playSequence).toHaveBeenCalledTimes(5)
    const steps = engine.playSequence.mock.calls[0][0]
    expect(steps).toHaveLength(2)
    expect(steps[0].hz).toBeCloseTo(261.6256, 3)
    expect(steps[1].hz).toBeCloseTo(391.9954, 3)
    expect(steps.map((s: { ms: number; gapMs: number }) => [s.ms, s.gapMs])).toEqual([[600, 350], [600, 0]])
    expect(stepsFor(lesson().watch)).toEqual(steps)
    expect(screen.getByTestId('ear-play').getAttribute('aria-label')).toBe('Play the sounds again')
    expect(screen.getByTestId('ear-sound-hint')).not.toBeNull()
  })

  it('names no note, order or answer in anything a screen reader hears before the answer', async () => {
    await open()
    fireEvent.click(screen.getByRole('button', { name: /let’s try one/i }))
    await screen.findByTestId('ear-question')
    expect(screen.queryByTestId('ear-figure')).toBeNull()
    expect(screen.getByTestId('ear-play').getAttribute('aria-label')).not.toMatch(/\b[A-G]\b|higher|lower|first|second/i)
    for (const button of screen.getAllByRole('button')) expect(button.hasAttribute('data-revealed')).toBe(false)
  })

  it('Watch shows its answer, the reason and the written notes; Together and Your turn do not until settled', async () => {
    await open()
    expect(screen.getByRole('button', { name: /the second one/i }).hasAttribute('data-revealed')).toBe(true)
    expect(screen.getByTestId('ear-why').textContent).toContain('The second sound was higher')
    expect(screen.getByTestId('ear-figure')).not.toBeNull()
    for (const b of screen.getAllByRole('button', { name: /the (first|second) one/i })) expect((b as HTMLButtonElement).disabled).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: /let’s try one/i }))
    await screen.findByTestId('ear-question')
    expect(screen.queryByTestId('ear-why')).toBeNull()
    expect(screen.queryByTestId('ear-figure')).toBeNull()
  })

  it('sends only a tapped choice id, and never anything typed', async () => {
    await open()
    fireEvent.click(screen.getByRole('button', { name: /let’s try one/i }))
    fireEvent.click(await screen.findByRole('button', { name: /the first one/i }))
    await waitFor(() => expect(answer).toHaveBeenCalledWith('E1', 'together', 0, 'first'))
    expect(answer).toHaveBeenCalledTimes(1)
    expect(document.querySelector('input, textarea')).toBeNull()
  })

  it('a second miss shows the answer and why; no one is called wrong and no score, count or timer appears', async () => {
    answer.mockResolvedValueOnce({ understood: true, correct: true })
      .mockResolvedValueOnce({ understood: true, correct: false, tries_left: 1 })
      .mockResolvedValueOnce({ understood: true, correct: false, tries_left: 0, reveal: { choice: 'second', why: 'The second sound was higher.' } })
    await open()
    await toYourTurn()
    fireEvent.click(await screen.findByRole('button', { name: /the first one/i }))
    await screen.findByText(/have another listen/i)
    fireEvent.click(screen.getByRole('button', { name: /the first one/i }))
    await screen.findByText(/here it is, and here is why/i)
    expect(screen.getByRole('button', { name: /the second one/i }).hasAttribute('data-revealed')).toBe(true)
    expect(screen.getByTestId('ear-why').textContent).toContain('The second sound was higher.')
    expect(screen.getByTestId('ear-figure')).not.toBeNull()
    const text = document.body.textContent ?? ''
    for (const banned of [/wrong/i, /incorrect/i, /score/i, /\d+\s*(of|\/)\s*\d+/, /%/, /streak/i, /\btimer\b/i, /good ear/i, /talent/i]) {
      expect(text).not.toMatch(banned)
    }
  })

  it('a device that cannot make tones starts on the written version and offers no Listen button', async () => {
    engine.toneSupported.mockReturnValue(false)
    await open()
    expect(screen.getByTestId('ear-no-sound').textContent).toMatch(/can’t make sounds here/i)
    expect(screen.queryByTestId('ear-play')).toBeNull()
    expect(screen.queryByTestId('ear-toggle')).toBeNull()
    expect(screen.getByTestId('ear-question').textContent).toContain('Look at the two notes.')
    expect(screen.getByTestId('ear-figure')).not.toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /let’s try one/i }))
    fireEvent.click(await screen.findByRole('button', { name: /the first one/i }))
    await waitFor(() => expect(answer).toHaveBeenCalledWith('E1', 'together', 0, 'first'))
    expect(engine.playSequence).not.toHaveBeenCalled()
  })

  it('a muted or blocked device says so plainly and the child can read the notes instead, then listen again', async () => {
    engine.playSequence.mockResolvedValue({ ok: false, reason: 'suspended' })
    await open()
    fireEvent.click(screen.getByTestId('ear-play'))
    expect((await screen.findByTestId('ear-blocked')).textContent).toMatch(/no sound came out/i)
    fireEvent.click(screen.getByTestId('ear-toggle'))
    expect(screen.getByTestId('ear-question').textContent).toContain('Look at the two notes.')
    expect(screen.queryByTestId('ear-play')).toBeNull()
    expect(engine.stopAllTones).toHaveBeenCalled()
    fireEvent.click(screen.getByTestId('ear-toggle'))
    expect(screen.getByTestId('ear-play')).not.toBeNull()
  })

  it('a written-only miss says "look" rather than "listen"', async () => {
    engine.toneSupported.mockReturnValue(false)
    answer.mockResolvedValueOnce({ understood: true, correct: true })
      .mockResolvedValueOnce({ understood: true, correct: false, tries_left: 1 })
    await open()
    await toYourTurn()
    fireEvent.click(await screen.findByRole('button', { name: /the first one/i }))
    await screen.findByText(/have another look/i)
  })

  it('reports the finished round once, with nothing about any answer, and a new round reports again', async () => {
    answer.mockResolvedValue({ understood: true, correct: false, tries_left: 0, reveal: { choice: 'second', why: 'why' } })
    await open()
    fireEvent.click(screen.getByRole('button', { name: /let’s try one/i }))
    fireEvent.click(await screen.findByRole('button', { name: /the first one/i }))
    await screen.findByText(/here it is, and here is why/i)
    fireEvent.click(screen.getByRole('button', { name: /^next$/i }))
    for (let i = 0; i < 3; i += 1) {
      expect(finish).not.toHaveBeenCalled()
      fireEvent.click(await screen.findByRole('button', { name: /the first one/i }))
      await screen.findByText(/here it is, and here is why/i)
      fireEvent.click(screen.getByRole('button', { name: /^next$/i }))
    }
    await screen.findByText(/that is the round/i)
    expect(finish).toHaveBeenCalledTimes(1)
    expect(finish).toHaveBeenCalledWith('E1')
    expect(finish.mock.calls[0]).toHaveLength(1)
    expect(document.body.textContent).not.toMatch(/\d/)
    load.mockResolvedValue({ ...lesson(), lesson_id: 'E2' })
    fireEvent.click(screen.getByRole('button', { name: /another round/i }))
    await screen.findByTestId('ear-question')
    expect(finish).toHaveBeenCalledTimes(1)
  })

  it("registers Bede's voice with the engine, and stops every tone when the screen closes", async () => {
    const voice = { stop: vi.fn(), isSpeaking: () => false }
    const { view } = await open(vi.fn(), voice)
    expect(engine.setVoiceGuard).toHaveBeenCalledWith(voice)
    engine.stopAllTones.mockClear()
    view.unmount()
    expect(engine.stopAllTones).toHaveBeenCalled()
    expect(engine.setVoiceGuard).toHaveBeenLastCalledWith(null)
  })

  it("reads only the round's own server-written lines in Bede's voice, and moving on silences a tone", async () => {
    const onSpeak = vi.fn()
    await open(onSpeak)
    await waitFor(() => expect(onSpeak).toHaveBeenCalledWith(spokenText(lesson().watch, false)))
    for (const [text] of onSpeak.mock.calls) {
      expect(text).toMatch(/Which sound was higher|You will hear|Yes, that’s it|Here it is/)
    }
    engine.stopAllTones.mockClear()
    fireEvent.click(screen.getByRole('button', { name: /let’s try one/i }))
    expect(engine.stopAllTones).toHaveBeenCalled()
  })

  it('has no Listen target below 44px and no drag-only control (class contract; jsdom lays nothing out)', async () => {
    await open()
    expect(screen.getByTestId('ear-play').className).toMatch(/min-h-16/)
    for (const b of screen.getAllByRole('group')[0].querySelectorAll('button')) expect(b.className).toMatch(/min-h-14/)
    expect(screen.getByTestId('ear-toggle').className).toMatch(/min-h-16/)
    expect(document.querySelector('[draggable], [onpointermove]')).toBeNull()
  })

  it('shows a trouble message and lets the child try again when a load fails', async () => {
    load.mockRejectedValueOnce(new Error('x'))
    render(<EarTraining transport={transport()} onClose={vi.fn()} />)
    expect((await screen.findByRole('alert')).textContent).toMatch(/could not be loaded/i)
    fireEvent.click(screen.getByRole('button', { name: /try again/i }))
    await screen.findByTestId('ear-question')
  })
})

describe('both languages', () => {
  const keys = (o: object, p = ''): string[] => Object.entries(o).flatMap(([k, v]) =>
    typeof v === 'object' && v !== null ? keys(v, `${p}${k}.`) : [`${p}${k}`])

  it('carry every key, and Spanish is not English', () => {
    expect(keys(es.earTraining).sort()).toEqual(keys(en.earTraining).sort())
    expect(es.earTraining.title).not.toBe(en.earTraining.title)
    expect(es.earTraining.listen).not.toBe(en.earTraining.listen)
  })

  it('never rate hearing or ask a feeling, in either language', () => {
    const banned = /talent|gifted|good ear|poor ear|perfect pitch|score|accuracy|wrong|incorrect|enjoy|beautiful|talento|buen oído|puntaje|incorrecto|hermoso|disfrut/i
    for (const copy of [en.earTraining, es.earTraining]) {
      for (const text of keys(copy).map((k) => k.split('.').reduce((o: any, part) => o[part], copy) as string)) {
        expect(text).not.toMatch(banned)
      }
    }
  })
})
