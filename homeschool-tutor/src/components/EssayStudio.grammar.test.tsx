/**
 * Essay Studio for grades 3-5 (docs/ESSAY_STUDIO.md, "Grades 3-5"): read a
 * model first (the server keeps the order too), tell a fable back, plan with
 * fixed prompts and starting ideas, write, then read it again aloud. "More
 * help" and "Try it myself" change only the fixed prompts. Bede plays no
 * audio here, and the essay waits for the other side in a refutation.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import type { EssayDraft } from '../services/essayStudioApi'
import EssayStudio from './EssayStudio'

const grammarDraft = (over: Partial<EssayDraft> = {}): EssayDraft => ({
  id: 'g1', subject: 'language_arts', exercise: 'fable', prompt: 'The fox and the crow.',
  title: 'The fox and the crow.', stage: 'task', status: 'active',
  model_source: '', model_observation: '', position: '', opposing_view: '', plan: [], text: '',
  reflection: '', next_step: null, version: 1, word_count: 0, paragraph_count: 0,
  typed_chars: 0, pasted_chars: 0, coaching: null,
  reflect_questions: ['Does your fable have a beginning, a middle and an end?'], uses_opposing_view: false,
  criteria: [{ id: 'sequence', label: 'The order of what happens', tier: 'form' }],
  persistence: 'saved', created_at: 'now', updated_at: 'now',
  grammar_stage: true, exercise_label: 'Write your own fable (fable)', model_read: false,
  structure_labels: ['Who is in your fable?', 'How does it end?'],
  starting_ideas: ['Two animals who must work together'],
  tell_back_prompt: 'Tell the fable you read back in your own words.',
  read_aloud_prompt: 'Read your writing out loud, slowly, from the start.',
  optional_follow_up: null,
  ...over,
})

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

let current: EssayDraft
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const method = init?.method ?? 'GET'
  if (url.endsWith('/support')) {
    const dir = JSON.parse(String(init!.body)).direction
    return json(dir === 'try_myself' ? { structure_labels: [], starting_ideas: [] }
      : { structure_labels: ['Who is in your fable?'], starting_ideas: ['A surprise'] })
  }
  if (method === 'PUT') {
    const body = JSON.parse(String(init!.body))
    return json({ version: body.version + 1, updated_at: 'now', persistence: 'saved' })
  }
  return json(current)
})
const puts = () => fetchMock.mock.calls.filter(([, i]) => i?.method === 'PUT').map(([, i]) => JSON.parse(String(i!.body)))

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear()
  vi.useFakeTimers({ shouldAdvanceTime: true })
  fetchMock.mockClear()
  vi.stubGlobal('fetch', fetchMock)
  current = grammarDraft()
})
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals() })

const open = async () => {
  render(<EssayStudio token="tok" studentName="Gil" draftId="g1" onClose={vi.fn()} />)
  await screen.findByLabelText('Your essay')
}
const tick = async (ms: number) => { await act(async () => { await vi.advanceTimersByTimeAsync(ms) }) }

describe('grades 3-5', () => {
  it('names the steps Read and plan, Write it, Read it again', async () => {
    await open()
    for (const p of ['ready', 'write', 'check'] as const) {
      expect(screen.getByRole('button', { name: new RegExp(en.essayStudio.partGrammar[p]) })).toBeTruthy()
    }
  })

  it('keeps the essay closed until the model is read, then sends model_read with the save', async () => {
    await open()
    const ta = screen.getByLabelText('Your essay') as HTMLTextAreaElement
    expect(ta.readOnly).toBe(true)
    expect(screen.getByTestId('essay-write-lock').textContent).toBe(en.essayStudio.modelFirst)
    fireEvent.click(screen.getByTestId('essay-model-read-button'))
    await tick(10)
    expect(puts().at(-1)?.model_read).toBe(true)
    // A fable is told back before the student invents their own.
    expect(screen.getByTestId('essay-write-lock').textContent).toBe(en.essayStudio.tellBackFirst)
    fireEvent.change(screen.getByLabelText('Tell the fable you read back in your own words.'), { target: { value: 'A fox and a crow.' } })
    expect(ta.readOnly).toBe(false)
    expect(screen.queryByTestId('essay-write-lock')).toBeNull()
    expect(screen.getByTestId('essay-model-read').textContent).toBe(en.essayStudio.modelReadDone)
  })

  it('asks the fable to be told back, and shows fixed plan prompts and starting ideas', async () => {
    await open()
    expect(screen.getByLabelText('Tell the fable you read back in your own words.')).toBeTruthy()
    expect(screen.getByTestId('essay-structure-labels').textContent).toContain('Who is in your fable?')
    expect(screen.getByTestId('essay-starting-ideas').textContent).toContain('Two animals who must work together')
    expect(screen.queryByText(en.essayStudio.positionHeading)).toBeNull()
  })

  it('offers More help and Try it myself at each step, changing only the prompts', async () => {
    await open()
    expect(screen.getAllByRole('button', { name: en.essayStudio.moreHelp }).length).toBe(3)
    fireEvent.click(screen.getAllByRole('button', { name: en.essayStudio.tryMyself })[0])
    await tick(10)
    expect(screen.queryByTestId('essay-structure-labels')).toBeNull()
    expect(screen.queryByTestId('essay-starting-ideas')).toBeNull()
    fireEvent.click(screen.getAllByRole('button', { name: en.essayStudio.moreHelp })[0])
    await tick(10)
    expect(screen.getByTestId('essay-starting-ideas').textContent).toContain('A surprise')
  })

  it('asks the student to read it aloud and plays no audio', async () => {
    current = grammarDraft({ model_read: true, stage: 'reflect', text: 'A fox wanted grapes.',
      optional_follow_up: 'If you like: how will doing something different change how you feel?' })
    const speak = vi.fn()
    vi.stubGlobal('speechSynthesis', { speak, cancel: vi.fn() })
    await open()
    expect(screen.getByTestId('essay-read-aloud').textContent).toBe('Read your writing out loud, slowly, from the start.')
    expect(screen.getByTestId('essay-optional-follow-up').textContent).toMatch(/^If you like/)
    expect(speak).not.toHaveBeenCalled()
    expect(fetchMock.mock.calls.some(([u]) => String(u).includes('/speak'))).toBe(false)
  })

  it('never shows a rating, level or score to the student', async () => {
    await open()
    const text = document.body.textContent ?? ''
    for (const word of ['modeled', 'guided', 'independent', 'rating', 'score', 'secure', 'grade ']) {
      expect(text.toLowerCase()).not.toContain(word)
    }
  })
})

describe('the other side first', () => {
  it('keeps a new refutation closed until the other side is written', async () => {
    current = grammarDraft({ grammar_stage: false, exercise: 'refutation', uses_opposing_view: true,
      structure_labels: [], starting_ideas: [], tell_back_prompt: null, read_aloud_prompt: null })
    await open()
    const ta = screen.getByLabelText('Your essay') as HTMLTextAreaElement
    expect(ta.readOnly).toBe(true)
    expect(screen.getByTestId('essay-write-lock').textContent).toBe(en.essayStudio.opposingFirst)
  })

  it('never locks writing already there', async () => {
    current = grammarDraft({ grammar_stage: false, exercise: 'refutation', uses_opposing_view: true,
      text: 'Written before.', structure_labels: [], starting_ideas: [] })
    await open()
    expect((screen.getByLabelText('Your essay') as HTMLTextAreaElement).readOnly).toBe(false)
  })

  it('treats a model_first refusal as a refusal, not a version conflict', async () => {
    current = grammarDraft({ model_read: true, text: 'x' })
    await open()
    fetchMock.mockImplementationOnce(async () => new Response(JSON.stringify({ detail: { code: 'model_first' } }),
      { status: 409, headers: { 'Content-Type': 'application/json' } }))
    fireEvent.change(screen.getByLabelText('Your essay'), { target: { value: 'xy' } })
    await tick(2000)
    expect(screen.getByTestId('essay-notice').textContent).toBe(en.essayStudio.modelFirst)
    expect(screen.queryByTestId('essay-conflict-copy')).toBeNull()
  })
})

describe('short screens', () => {
  // With the keyboard open at 200% text, a footer pinned to the bottom took
  // most of the screen and sat over the editor (measured in Chromium,
  // docs/ESSAY_STUDIO.md). jsdom evaluates no media query, so this pins the
  // class contract; the layout itself was checked in a real browser.
  it('never pins the footer on a short screen', async () => {
    await open()
    expect(document.querySelector('footer')!.className).not.toContain('short:sticky')
  })
})

describe('a large text size counts as a smaller screen', () => {
  it('lets the whole page scroll when few lines of text fit, and pins the frame otherwise', async () => {
    const root = document.documentElement
    const before = root.style.fontSize
    vi.stubGlobal('innerHeight', 844)
    root.style.fontSize = '16px'
    await open()
    expect(document.querySelector('[role=dialog]')!.getAttribute('data-cramped')).toBeNull()
    await act(async () => { root.style.fontSize = '32px' })
    await tick(10)
    expect(document.querySelector('[role=dialog]')!.getAttribute('data-cramped')).toBe('true')
    root.style.fontSize = before
  })
})
