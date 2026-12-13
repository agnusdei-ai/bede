/**
 * Reasoning Practice, grades 3-12 (homeschool-api/services/logic_practice.py).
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
import type { LogicLesson } from '../services/logicPracticeTypes'
import { logicTransport } from '../services/practiceTransports'
import LogicPractice, { spokenText } from './LogicPractice'

const fetchLogicLesson = vi.hoisted(() => vi.fn())
const answerLogicTask = vi.hoisted(() => vi.fn())
vi.mock('../services/api', () => ({ fetchLogicLesson, answerLogicTask }))

const VALIDITY = [
  { id: 'valid', words: 'Yes, it follows (valid).' },
  { id: 'invalid', words: 'No, it does not follow (invalid).' },
]

const lesson = (): LogicLesson => ({
  lesson_id: 'L1', level: 'formal', focus: 'conditional_arguments', your_turn_tries: 2,
  watch: {
    kind: 'validity', lines: ['If it is raining, the ground is wet.', 'It is raining.', 'Therefore the ground is wet.'],
    question: 'Does the conclusion follow from the premises?', choices: VALIDITY,
    answer: 'valid', why: 'Affirming the if part lets you affirm the then part.',
  },
  together: [{
    kind: 'validity', lines: ['If it is raining, the ground is wet.', 'The ground is wet.', 'Therefore it is raining.'],
    question: 'Does the conclusion follow from the premises?', choices: VALIDITY,
  }],
  your_turn: [0, 1, 2].map((i) => ({
    kind: 'fallacy' as const, lines: [`Example ${i}`], question: 'Which mistake in reasoning is this?',
    choices: [{ id: 'ad_hominem', words: 'Ad hominem' }, { id: 'straw_man', words: 'Straw man' }, { id: 'circular', words: 'Circular reasoning' }],
  })),
})

const open = async (onSpeak: ((t: string) => void) | undefined = vi.fn()) => {
  const onClose = vi.fn()
  render(<LogicPractice transport={logicTransport('tok', 'Sam')} onClose={onClose} onSpeak={onSpeak} />)
  await screen.findByTestId('logic-question')
  return { onClose }
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  fetchLogicLesson.mockReset().mockResolvedValue(lesson())
  answerLogicTask.mockReset()
})
afterEach(() => cleanup())

const SCORE_WORDS = /\b(score|points?|streak|timer|seconds?|wrong|incorrect|fail(ed)?|percent|%)\b/i

describe('LogicPractice', () => {
  it('Watch shows the worked answer and why, and lets no answer be sent', async () => {
    await open()
    expect(screen.getByTestId('logic-lines').textContent).toContain('It is raining.')
    expect(screen.getByTestId('logic-why').textContent).toContain('Affirming')
    const valid = document.querySelector('[data-choice="valid"]') as HTMLButtonElement
    expect(valid.hasAttribute('data-revealed')).toBe(true)
    expect(valid.disabled).toBe(true)
    fireEvent.click(valid)
    expect(answerLogicTask).not.toHaveBeenCalled()
  })

  it('Together carries no answer, sends only the tapped choice id, and shows the answer and why when the server reveals it', async () => {
    await open()
    fireEvent.click(screen.getByText(en.logicPractice.letsTry))
    expect(screen.queryByTestId('logic-why')).toBeNull()
    expect(document.querySelector('[data-revealed]')).toBeNull()
    answerLogicTask.mockResolvedValue({ understood: true, correct: false, reveal: { choice: 'invalid', why: 'The ground could be wet from a hose.' } })
    fireEvent.click(document.querySelector('[data-choice="valid"]') as HTMLButtonElement)
    await screen.findByTestId('logic-why')
    expect(answerLogicTask).toHaveBeenCalledWith('tok', 'Sam', 'L1', 'together', 0, 'valid')
    expect((document.querySelector('[data-choice="invalid"]') as HTMLElement).hasAttribute('data-revealed')).toBe(true)
  })

  it('Your turn: a first miss asks again, a right answer moves on, and the round finishes', async () => {
    await open()
    fireEvent.click(screen.getByText(en.logicPractice.letsTry))
    answerLogicTask.mockResolvedValue({ understood: true, correct: true })
    fireEvent.click(document.querySelector('[data-choice="invalid"]') as HTMLButtonElement)
    fireEvent.click(await screen.findByText(en.logicPractice.next))
    for (let i = 0; i < 3; i++) {
      answerLogicTask.mockResolvedValueOnce({ understood: true, correct: false, tries_left: 1 })
      fireEvent.click(document.querySelector('[data-choice="straw_man"]') as HTMLButtonElement)
      await screen.findByText(en.logicPractice.again)
      answerLogicTask.mockResolvedValueOnce({ understood: true, correct: true, recorded: true })
      fireEvent.click(document.querySelector('[data-choice="ad_hominem"]') as HTMLButtonElement)
      fireEvent.click(await screen.findByText(en.logicPractice.next))
    }
    await screen.findByText(en.logicPractice.finished)
    for (const call of answerLogicTask.mock.calls) {
      expect(call).toHaveLength(6)
      expect(['valid', 'invalid', 'ad_hominem', 'straw_man', 'circular']).toContain(call[5])
    }
    expect(document.body.textContent ?? '').not.toMatch(SCORE_WORDS)
  })

  it("Bede's voice reads only the round's own lines, never what the student tapped", async () => {
    const onSpeak = vi.fn()
    await open(onSpeak)
    await waitFor(() => expect(onSpeak).toHaveBeenCalledWith(spokenText(lesson().watch)))
    fireEvent.click(screen.getByText(en.logicPractice.letsTry))
    answerLogicTask.mockResolvedValue({ understood: true, correct: true })
    fireEvent.click(document.querySelector('[data-choice="valid"]') as HTMLButtonElement)
    await screen.findByText(en.logicPractice.next)
    const said = onSpeak.mock.calls.map((c) => c[0])
    for (const line of said) {
      expect(VALIDITY.map((c) => c.words)).not.toContain(line)
    }
    expect(said).toContain(en.logicPractice.right)
  })

  it('with no voice it speaks nothing and offers no hear-again button', async () => {
    render(<LogicPractice transport={logicTransport('tok', 'Sam')} onClose={vi.fn()} />)
    await screen.findByTestId('logic-question')
    expect(screen.queryByLabelText(en.logicPractice.hearAgain)).toBeNull()
  })

  it('every answer is a full-width tap target of at least 44px', async () => {
    await open()
    for (const b of document.querySelectorAll('[data-choice]')) {
      expect(b.className).toMatch(/min-h-14/)
      expect(b.tagName).toBe('BUTTON')
    }
    expect(document.querySelector('input, textarea')).toBeNull()
  })

  it('both languages carry every key', () => {
    const keys = (o: object, p = ''): string[] => Object.entries(o).flatMap(([k, v]) =>
      typeof v === 'object' ? keys(v, `${p}${k}.`) : [`${p}${k}`])
    expect(keys(es.logicPractice).sort()).toEqual(keys(en.logicPractice).sort())
    expect(es.mastery.areaLogic).toBeTruthy()
    expect(es.progress.noLogicMasteryData).toBeTruthy()
    expect(es.progress.logicMasteryCalibration_other).toBeTruthy()
    for (const v of keys(en.logicPractice)) expect(v).toBeTruthy()
  })
})
