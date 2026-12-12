/**
 * Music Practice, grades 3-12 (homeschool-api/services/music_practice.py).
 * The screen draws what the server sends and asks the server whether a tap
 * is right. These tests pin the three steps, that only taps on the
 * question's own choices are ever sent (no free text), that Watch shows its
 * answer and the reason while Together and Your turn never do until a miss
 * is settled, that a second miss shows the answer and why, that Bede's voice
 * reads only the round's own server-written lines, that no score, timer or
 * streak appears and the screen never says "wrong", the 44px targets (as a
 * class contract, since jsdom lays nothing out), and that both languages
 * carry every key.
 */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import type { MusicLesson } from '../services/musicPracticeTypes'
import { musicTransport } from '../services/practiceTransports'
import MusicPractice, { spokenText } from './MusicPractice'

const fetchMusicLesson = vi.hoisted(() => vi.fn())
const answerMusicTask = vi.hoisted(() => vi.fn())
vi.mock('../services/api', () => ({ fetchMusicLesson, answerMusicTask }))

const CHOICES = [
  { id: 'short', words: 'Not enough, the bar is short' },
  { id: 'full', words: 'Yes, exactly a full bar' },
  { id: 'long', words: 'Too much, the bar is overfull' },
]
const BAR = {
  type: 'rhythm' as const, time: '4/4',
  items: [{ value: 'quarter' as const, rest: false, missing: false }, { value: 'half' as const, rest: false, missing: false }],
}

const lesson = (): MusicLesson => ({
  lesson_id: 'M1', level: '3', focus: 'musical_elements', your_turn_tries: 2,
  watch: {
    kind: 'bar_check', lines: [], figure: BAR, question: 'Do the notes add up to a full bar of 4/4?',
    choices: CHOICES, answer: 'short', why: 'The notes in this bar add up to 3 quarter notes.',
  },
  together: [{ kind: 'bar_check', lines: [], figure: BAR, question: 'Do the notes add up to a full bar of 4/4?', choices: CHOICES }],
  your_turn: [0, 1, 2].map(() => ({
    kind: 'note_beats' as const, lines: [], question: 'How many beats does this note get?',
    figure: { type: 'staff' as const, clef: 'treble' as const, position: 3 },
    choices: [{ id: 'b1_1', words: '1 beat' }, { id: 'b2_1', words: '2 beats' }, { id: 'b4_1', words: '4 beats' }],
  })),
})

const open = async (onSpeak: ((t: string) => void) | undefined = vi.fn()) => {
  const onClose = vi.fn()
  render(<MusicPractice transport={musicTransport('tok', 'Sam')} onClose={onClose} onSpeak={onSpeak} />)
  await screen.findByTestId('music-question')
  return { onClose }
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  fetchMusicLesson.mockReset().mockResolvedValue(lesson())
  answerMusicTask.mockReset()
})
afterEach(() => cleanup())

const SCORE_WORDS = /\b(score|points?|streak|timer|seconds?|wrong|incorrect|fail(ed)?|percent|%)\b/i
const click = (id: string) => fireEvent.click(document.querySelector(`[data-choice="${id}"]`) as HTMLButtonElement)

describe('MusicPractice', () => {
  it('Watch shows the picture, the worked answer and why, and lets no answer be sent', async () => {
    await open()
    expect(screen.getByTestId('music-rhythm')).toBeTruthy()
    expect(screen.getByTestId('music-why').textContent).toContain('3 quarter notes')
    const short = document.querySelector('[data-choice="short"]') as HTMLButtonElement
    expect(short.hasAttribute('data-revealed')).toBe(true)
    expect(short.disabled).toBe(true)
    fireEvent.click(short)
    expect(answerMusicTask).not.toHaveBeenCalled()
  })

  it('Together carries no answer, sends only the tapped choice id, and shows the answer and why when the server reveals it', async () => {
    await open()
    fireEvent.click(screen.getByText(en.musicPractice.letsTry))
    expect(screen.queryByTestId('music-why')).toBeNull()
    expect(document.querySelector('[data-revealed]')).toBeNull()
    answerMusicTask.mockResolvedValue({ understood: true, correct: false, reveal: { choice: 'short', why: 'The bar needs one more beat.' } })
    click('full')
    await screen.findByTestId('music-why')
    expect(answerMusicTask).toHaveBeenCalledWith('tok', 'Sam', 'M1', 'together', 0, 'full')
    expect((document.querySelector('[data-choice="short"]') as HTMLElement).hasAttribute('data-revealed')).toBe(true)
  })

  it('Your turn: a first miss asks again, a right answer moves on, and the round finishes', async () => {
    await open()
    fireEvent.click(screen.getByText(en.musicPractice.letsTry))
    answerMusicTask.mockResolvedValue({ understood: true, correct: true })
    click('short')
    fireEvent.click(await screen.findByText(en.musicPractice.next))
    for (let i = 0; i < 3; i++) {
      answerMusicTask.mockResolvedValueOnce({ understood: true, correct: false, tries_left: 1 })
      click('b4_1')
      await screen.findByText(en.musicPractice.again)
      answerMusicTask.mockResolvedValueOnce({ understood: true, correct: true, recorded: true })
      click('b2_1')
      fireEvent.click(await screen.findByText(en.musicPractice.next))
    }
    await screen.findByText(en.musicPractice.finished)
    for (const call of answerMusicTask.mock.calls) {
      expect(call).toHaveLength(6)
      expect(['short', 'full', 'long', 'b1_1', 'b2_1', 'b4_1']).toContain(call[5])
    }
    expect(document.body.textContent ?? '').not.toMatch(SCORE_WORDS)
  })

  it('the second miss shows the answer and why, and a check that failed is not counted', async () => {
    await open()
    fireEvent.click(screen.getByText(en.musicPractice.letsTry))
    answerMusicTask.mockResolvedValue({ understood: true, correct: true })
    click('short')
    fireEvent.click(await screen.findByText(en.musicPractice.next))
    answerMusicTask.mockRejectedValueOnce(new Error('network'))
    click('b4_1')
    await screen.findByText(en.musicPractice.checkTrouble)
    answerMusicTask.mockResolvedValueOnce({ understood: true, correct: false, tries_left: 0, reveal: { choice: 'b2_1', why: 'A half note lasts 2 beats.' } })
    click('b4_1')
    await screen.findByText(en.musicPractice.shown)
    expect(screen.getByTestId('music-why').textContent).toContain('half note')
    expect((document.querySelector('[data-choice="b2_1"]') as HTMLElement).hasAttribute('data-revealed')).toBe(true)
  })

  it("Bede's voice reads only the round's own lines, never what the student tapped", async () => {
    const onSpeak = vi.fn()
    await open(onSpeak)
    await waitFor(() => expect(onSpeak).toHaveBeenCalledWith(spokenText(lesson().watch)))
    fireEvent.click(screen.getByText(en.musicPractice.letsTry))
    answerMusicTask.mockResolvedValue({ understood: true, correct: true })
    click('full')
    await screen.findByText(en.musicPractice.next)
    const said = onSpeak.mock.calls.map((c) => c[0])
    for (const line of said) {
      expect(CHOICES.map((c) => c.words)).not.toContain(line)
    }
    expect(said).toContain(en.musicPractice.right)
    // Never as music: nothing says the round plays or sounds like anything.
    expect(said.join(' ')).not.toMatch(/\b(listen|sounds like|play)\b/i)
  })

  it('with no voice it speaks nothing and offers no hear-again button', async () => {
    render(<MusicPractice transport={musicTransport('tok', 'Sam')} onClose={vi.fn()} />)
    await screen.findByTestId('music-question')
    expect(screen.queryByLabelText(en.musicPractice.hearAgain)).toBeNull()
  })

  it('every answer is a full-width tap target of at least 44px, by tap alone', async () => {
    await open()
    for (const b of document.querySelectorAll('[data-choice]')) {
      expect(b.className).toMatch(/min-h-14/)
      expect(b.tagName).toBe('BUTTON')
    }
    expect(document.querySelector('input, textarea, [draggable="true"]')).toBeNull()
  })

  it('draws the picture a question carries and no answer in its name', async () => {
    await open()
    fireEvent.click(screen.getByText(en.musicPractice.letsTry))
    answerMusicTask.mockResolvedValue({ understood: true, correct: true })
    click('full')
    fireEvent.click(await screen.findByText(en.musicPractice.next))
    const staff = screen.getByTestId('music-staff')
    expect(staff.getAttribute('aria-label')).toBe('One note on the treble clef staff')
    expect(staff.getAttribute('aria-label')).not.toMatch(/\b[A-G]\b|beat/)
  })

  it('both languages carry every key', () => {
    const keys = (o: object, p = ''): string[] => Object.entries(o).flatMap(([k, v]) =>
      typeof v === 'object' ? keys(v, `${p}${k}.`) : [`${p}${k}`])
    expect(keys(es.musicPractice).sort()).toEqual(keys(en.musicPractice).sort())
    expect(es.mastery.areaMusic).toBeTruthy()
    for (const v of keys(en.musicPractice)) expect(v).toBeTruthy()
  })
})
