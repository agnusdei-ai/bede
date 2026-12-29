/**
 * Essay Studio (docs/ESSAY_STUDIO.md): the draft saves itself with its
 * version and the typed/pasted counts, says "Saved" only after the server
 * answers, keeps unacknowledged writing on the device, never silently
 * overwrites either copy on a 409, shows coaching without ever putting it in
 * the draft, keeps the editor's text, cursor and scroll across the
 * small-screen switch, and opens a finished essay read-only.
 */
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import type { EssayDraft } from '../services/essayStudioApi'
import { trackRequest } from '../services/openSessions'
import { useSessionStore } from '../store/sessionStore'
import EssayStudio, { AUTOSAVE_DELAY_MS, SAVE_RETRY_MS, safetyCopyKey } from './EssayStudio'

const sampleDraft = (over: Partial<EssayDraft> = {}): EssayDraft => ({
  id: 'd1', subject: 'language_arts', exercise: 'refutation', prompt: 'Was Brutus right to join the conspiracy?',
  title: 'Was Brutus right', stage: 'draft', status: 'active',
  model_source: '', model_observation: '', position: '', opposing_view: '', plan: [], text: 'Hello',
  reflection: '', next_step: null, version: 3, word_count: 1, paragraph_count: 1,
  typed_chars: 5, pasted_chars: 0, coaching: null,
  reflect_questions: ['Did I state the other side fairly?'], uses_opposing_view: true,
  criteria: [{ id: 'position', label: 'Position', tier: 'reasoning' }],
  persistence: 'saved', created_at: '2026-11-28T10:00:00Z', updated_at: '2026-11-28T10:00:00Z',
  ...over,
})

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

type Handler = (url: string, init?: RequestInit) => Promise<Response> | Response
let onGet: Handler
let onPut: Handler
let onCoach: Handler
let onComplete: Handler
const fetchMock = vi.fn(async (url: string, init?: RequestInit) => {
  const method = init?.method ?? 'GET'
  if (url.endsWith('/coach')) return onCoach(url, init)
  if (url.endsWith('/complete')) return onComplete(url, init)
  if (method === 'PUT') return onPut(url, init)
  return onGet(url, init)
})
const puts = () => fetchMock.mock.calls.filter(([, i]) => i?.method === 'PUT').map(([, i]) => JSON.parse(String(i!.body)))

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear()
  vi.useFakeTimers({ shouldAdvanceTime: true })
  fetchMock.mockClear()
  vi.stubGlobal('fetch', fetchMock)
  onGet = () => json(sampleDraft())
  onPut = (_u, i) => json({ version: JSON.parse(String(i!.body)).version + 1, updated_at: 'now', persistence: 'saved' })
  onCoach = () => json({ coaching: {
    draft_version: 4, created_at: 'now', stage: 'examine', formative: true, criterion: 'opposing_view',
    label: 'The other side', tier: 'reasoning', note: 'Your reply answers the other side directly.',
    question: 'What would a friend of Caesar say first?', analysis: { word_count: 1, paragraph_count: 1, sentence_count: 1 },
  } })
  onComplete = () => json(sampleDraft({ status: 'finished', version: 5 }))
})
afterEach(() => { cleanup(); vi.useRealTimers(); vi.unstubAllGlobals(); sessionStorage.clear() })

const open = async (onClose = vi.fn()) => {
  render(<EssayStudio token="tok" studentName="Ada" draftId="d1" onClose={onClose} />)
  await screen.findByLabelText('Your essay')
  return onClose
}
const tick = async (ms: number) => { await act(async () => { await vi.advanceTimersByTimeAsync(ms) }) }
const status = () => screen.getByTestId('essay-save-status').textContent

describe('autosave', () => {
  it('sends the version and the typed and pasted increments after typing stops', async () => {
    await open()
    const ta = screen.getByLabelText('Your essay')
    fireEvent.change(ta, { target: { value: 'Hello there' } })        // 6 typed
    fireEvent.paste(ta, { clipboardData: { getData: () => 'abcd' } })
    fireEvent.change(ta, { target: { value: 'Hello thereabcd' } })    // 4 pasted
    expect(puts()).toHaveLength(0)
    await tick(AUTOSAVE_DELAY_MS + 50)
    expect(puts()).toHaveLength(1)
    expect(puts()[0]).toMatchObject({ version: 3, text: 'Hello thereabcd', typed_chars: 6, pasted_chars: 4 })
    // The next save sends only what was added since, against the new version.
    fireEvent.change(ta, { target: { value: 'Hello thereabcd!' } })
    await tick(AUTOSAVE_DELAY_MS + 50)
    expect(puts()[1]).toMatchObject({ version: 4, typed_chars: 1, pasted_chars: 0 })
  })

  it('says Saved only after the server answers', async () => {
    let answer!: (r: Response) => void
    onPut = () => new Promise<Response>((r) => { answer = r })
    await open()
    fireEvent.change(screen.getByLabelText('Your essay'), { target: { value: 'Hello again' } })
    await tick(AUTOSAVE_DELAY_MS + 50)
    expect(status()).toBe('Saving…')
    await act(async () => { answer(json({ version: 4, updated_at: 'now', persistence: 'saved' })) })
    expect(status()).toBe('Saved')
  })

  it('keeps writing on the device when the network fails, and retries', async () => {
    let fail = true
    onPut = (_u, i) => {
      if (fail) throw new TypeError('Load failed')
      return json({ version: JSON.parse(String(i!.body)).version + 1, updated_at: 'now', persistence: 'saved' })
    }
    await open()
    fireEvent.change(screen.getByLabelText('Your essay'), { target: { value: 'Hello, kept safe' } })
    await tick(AUTOSAVE_DELAY_MS + 50)
    expect(status()).toBe(en.essayStudio.saveFailed)
    expect((screen.getByLabelText('Your essay') as HTMLTextAreaElement).value).toBe('Hello, kept safe')
    expect(JSON.parse(sessionStorage.getItem(safetyCopyKey('Ada', 'd1'))!).fields.text).toBe('Hello, kept safe')
    fail = false
    await tick(SAVE_RETRY_MS + 50)
    expect(status()).toBe('Saved')
    expect(sessionStorage.getItem(safetyCopyKey('Ada', 'd1'))).toBeNull()
  })

  it('on a version conflict loads the newer copy, says so, and keeps the unsaved text to copy from', async () => {
    let gets = 0
    onGet = () => json(gets++ === 0 ? sampleDraft() : sampleDraft({ version: 7, text: 'Newer text from the other tablet' }))
    onPut = () => json({ detail: { code: 'version_conflict', current_version: 7 } }, 409)
    await open()
    fireEvent.change(screen.getByLabelText('Your essay'), { target: { value: 'My unsaved sentence' } })
    await tick(AUTOSAVE_DELAY_MS + 50)
    expect((screen.getByLabelText('Your essay') as HTMLTextAreaElement).value).toBe('Newer text from the other tablet')
    expect(screen.getByTestId('essay-notice').textContent).toBe(en.essayStudio.conflict)
    const copy = within(screen.getByTestId('essay-conflict-copy')).getByRole('textbox') as HTMLTextAreaElement
    expect(copy.readOnly).toBe(true)
    expect(copy.value).toContain('My unsaved sentence')
    // The next save is against the server's version, not the stale one.
    onPut = (_u, i) => json({ version: JSON.parse(String(i!.body)).version + 1, updated_at: 'now', persistence: 'saved' })
    fireEvent.change(screen.getByLabelText('Your essay'), { target: { value: 'Newer text from the other tablet.' } })
    await tick(AUTOSAVE_DELAY_MS + 50)
    expect(puts().at(-1)).toMatchObject({ version: 7 })
  })

  it('restores an unacknowledged safety copy made against the same version', async () => {
    sessionStorage.setItem(safetyCopyKey('Ada', 'd1'), JSON.stringify({
      version: 3, stage: 'draft', fields: { ...sampleDraft(), text: 'Hello, from before the reload' },
    }))
    await open()
    expect((screen.getByLabelText('Your essay') as HTMLTextAreaElement).value).toBe('Hello, from before the reload')
    await tick(AUTOSAVE_DELAY_MS + 50)
    expect(puts()[0]).toMatchObject({ version: 3, text: 'Hello, from before the reload' })
  })
})

describe('coaching', () => {
  it('shows one formative note and question, and never puts it in the draft', async () => {
    await open()
    fireEvent.click(screen.getByRole('button', { name: en.essayStudio.ask }))
    expect(await screen.findByText('Your reply answers the other side directly.')).toBeTruthy()
    expect(screen.getByText('What would a friend of Caesar say first?')).toBeTruthy()
    expect(screen.getByTestId('essay-formative').textContent).toBe(en.essayStudio.formative)
    expect((screen.getByLabelText('Your essay') as HTMLTextAreaElement).value).toBe('Hello')
    for (const box of screen.getAllByRole('textbox')) {
      expect((box as HTMLInputElement).value).not.toContain('Caesar')
    }
    expect(screen.queryByRole('button', { name: /insert|apply|use this|copy/i })).toBeNull()
    const coach = fetchMock.mock.calls.find(([u]) => String(u).endsWith('/coach'))!
    expect(JSON.parse(String(coach[1]!.body))).toEqual({ version: 3 })
    expect(screen.getByTestId('essay-announcement').textContent).toBe(en.essayStudio.coachingReady)
  })

  it('shows the safeguarding message and no coaching', async () => {
    onCoach = () => json({ safeguarding: true, message: 'Please talk to a grown-up you trust.' })
    await open()
    fireEvent.click(screen.getByRole('button', { name: en.essayStudio.ask }))
    expect((await screen.findByTestId('essay-safeguarding')).textContent).toBe('Please talk to a grown-up you trust.')
    expect(screen.queryByTestId('essay-coaching')).toBeNull()
  })

  it.each([[429, en.essayStudio.rateLimited], [503, en.essayStudio.unavailable]])('says so plainly on %i', async (code, text) => {
    onCoach = () => json({ detail: 'x' }, code)
    await open()
    fireEvent.click(screen.getByRole('button', { name: en.essayStudio.ask }))
    expect((await screen.findByTestId('essay-notice')).textContent).toBe(text)
  })
})

describe('finishing an essay that may hold a disclosure', () => {
  const finish = async () => {
    fireEvent.click(screen.getByRole('button', { name: new RegExp(en.essayStudio.toCheck) }))
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: en.essayStudio.markComplete })) })
  }

  it('shows the supportive message in the finished view, and it stays there', async () => {
    onComplete = () => json({ ...sampleDraft({ status: 'finished', version: 5 }),
      safeguarding: true, message: 'Please talk to a grown-up you trust.' })
    await open()
    await finish()
    const shown = await screen.findByTestId('essay-finished-safeguarding')
    expect(shown.textContent).toBe('Please talk to a grown-up you trust.')
    expect(shown.closest('.hidden')).toBeNull()
    expect(screen.getAllByText(en.essayStudio.completed).length).toBeGreaterThan(0)
    await tick(10_000)
    expect(screen.getByTestId('essay-finished-safeguarding')).toBeTruthy()
  })

  it('keeps the message coaching already gave', async () => {
    onCoach = () => json({ safeguarding: true, message: 'Please talk to a grown-up you trust.' })
    await open()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: en.essayStudio.ask })) })
    await screen.findByTestId('essay-safeguarding')
    await finish()
    expect((await screen.findByTestId('essay-finished-safeguarding')).textContent).toBe('Please talk to a grown-up you trust.')
  })

  it('drops an ordinary redirect, and keeps an earlier supportive reply behind one', async () => {
    const ask = () => act(async () => { fireEvent.click(screen.getByRole('button', { name: en.essayStudio.ask })) })
    const redirect = () => json({ safeguarding: true, redirect: true, message: 'Let us stay on our lesson.' })
    onCoach = redirect
    await open()
    await ask()
    expect((await screen.findByTestId('essay-safeguarding')).textContent).toBe('Let us stay on our lesson.')
    await finish()
    await screen.findAllByText(en.essayStudio.completed)
    expect(screen.queryByText('Let us stay on our lesson.')).toBeNull()
    cleanup()

    onCoach = () => json({ safeguarding: true, message: 'Please talk to a grown-up you trust.' })
    await open()
    await ask()
    await screen.findByText('Please talk to a grown-up you trust.')
    onCoach = redirect
    await ask()
    await screen.findByText('Let us stay on our lesson.')
    await finish()
    expect((await screen.findByTestId('essay-finished-safeguarding')).textContent).toBe('Please talk to a grown-up you trust.')
  })

  it('shows nothing extra for an ordinary essay', async () => {
    await open()
    await finish()
    await screen.findAllByText(en.essayStudio.completed)
    expect(screen.queryByTestId('essay-finished-safeguarding')).toBeNull()
  })
})

describe('the small-screen switch', () => {
  it('has correct pressed state, keeps both panels mounted, and keeps the cursor', async () => {
    await open()
    const group = screen.getByRole('group', { name: 'Show' })
    const draftBtn = within(group).getByRole('button', { name: en.essayStudio.viewDraft })
    const coachBtn = within(group).getByRole('button', { name: en.essayStudio.viewCoaching })
    expect(draftBtn.getAttribute('aria-pressed')).toBe('true')
    expect(coachBtn.getAttribute('aria-pressed')).toBe('false')
    expect(document.getElementById(coachBtn.getAttribute('aria-controls')!)).toBe(screen.getByTestId('essay-coaching-panel'))
    const ta = screen.getByLabelText('Your essay') as HTMLTextAreaElement
    ta.setSelectionRange(2, 4)
    fireEvent.click(coachBtn)
    expect(coachBtn.getAttribute('aria-pressed')).toBe('true')
    expect(screen.getByTestId('essay-draft-panel').className).toMatch(/(^|\s)hidden(\s|$)/)
    expect(screen.getByTestId('essay-draft-panel').className).toMatch(/lg:block/)
    // Still mounted, same element, same text.
    expect(screen.getByLabelText('Your essay')).toBe(ta)
    ta.setSelectionRange(0, 0)
    fireEvent.click(draftBtn)
    expect(ta.value).toBe('Hello')
    expect([ta.selectionStart, ta.selectionEnd]).toEqual([2, 4])
  })
})

describe('the workspace', () => {
  it('shows the question once and three plain steps, with no stage jargon', async () => {
    await open()
    const dialog = screen.getByRole('dialog')
    const text = dialog.textContent ?? ''
    expect(text.split('Was Brutus right').length - 1).toBe(1)
    const steps = within(screen.getByRole('navigation', { name: en.essayStudio.partsLabel })).getAllByRole('button')
    expect(steps.map((b) => b.textContent)).toEqual(['1Get ready', '2Write', '3Check it'])
    // A draft at the "draft" stage opens on Write.
    expect(steps[1].getAttribute('aria-current')).toBe('step')
    for (const jargon of ['Examine', 'Revise', 'Tier', 'Form', 'Next step']) expect(text).not.toContain(jargon)
  })

  it('keeps the model in its own labelled panel and shows the reflect questions', async () => {
    await open()
    const model = screen.getByTestId('essay-model-panel')
    expect(within(model).getByRole('heading').textContent).toBe(en.essayStudio.modelHeading)
    expect(model.contains(screen.getByLabelText('Your essay'))).toBe(false)
    expect(screen.getByTestId('essay-reflect-questions').textContent).toContain('Did I state the other side fairly?')
    expect(screen.getByLabelText(en.essayStudio.opposingLabelRefutation)).toBeTruthy()
  })

  it('has no other-side step for a narrative', async () => {
    onGet = () => json(sampleDraft({ exercise: 'narrative', uses_opposing_view: false }))
    await open()
    expect(screen.queryByLabelText(en.essayStudio.opposingLabelRefutation)).toBeNull()
    expect(screen.queryByLabelText(en.essayStudio.opposingLabel)).toBeNull()
  })

  it('asks for the story or claim in a refutation, and the other side in a thesis', async () => {
    await open()
    expect(screen.getByRole('heading', { name: en.essayStudio.opposingHeadingRefutation })).toBeTruthy()
    cleanup()
    onGet = () => json(sampleDraft({ exercise: 'thesis' }))
    await open()
    expect(screen.getByRole('heading', { name: en.essayStudio.opposingHeading })).toBeTruthy()
    expect(screen.getByLabelText(en.essayStudio.opposingLabel)).toBeTruthy()
  })

  it('stops retrying and keeps the writing when the essay is gone elsewhere', async () => {
    onPut = () => json({ detail: 'Record not found' }, 404)
    await open()
    fireEvent.change(screen.getByLabelText('Your essay'), { target: { value: 'Hello there' } })
    fireEvent.click(screen.getByRole('button', { name: en.essayStudio.finishToday }))
    expect((await screen.findByTestId('essay-notice')).textContent).toBe(en.essayStudio.goneElsewhere)
    expect((screen.getByTestId('essay-conflict-copy').querySelector('textarea') as HTMLTextAreaElement).value)
      .toContain('Hello there')
    const putCount = () => fetchMock.mock.calls.filter(([, init]) => (init as RequestInit | undefined)?.method === 'PUT').length
    const puts = putCount()
    vi.useFakeTimers()
    try {
      await act(async () => { vi.advanceTimersByTime(SAVE_RETRY_MS * 3) })
    } finally {
      vi.useRealTimers()
    }
    expect(putCount()).toBe(puts)
  })

  it('says before writing that a session-only draft goes when the sign-in ends', async () => {
    onGet = () => json(sampleDraft({ persistence: 'session', text: '' }))
    await open()
    expect(screen.getByTestId('essay-session-only').textContent).toBe(en.essayStudio.sessionOnly)
  })

  it('opens a finished essay read-only', async () => {
    onGet = () => json(sampleDraft({ status: 'finished' }))
    await open()
    expect((screen.getByLabelText('Your essay') as HTMLTextAreaElement).readOnly).toBe(true)
    for (const box of screen.getAllByRole('textbox')) expect((box as HTMLInputElement).readOnly).toBe(true)
    expect(screen.queryByRole('button', { name: en.essayStudio.ask })).toBeNull()
    expect(screen.queryByRole('button', { name: en.essayStudio.markComplete })).toBeNull()
  })

  it('Finish for today saves and then closes', async () => {
    const onClose = await open()
    fireEvent.change(screen.getByLabelText('Your essay'), { target: { value: 'Hello, last words' } })
    fireEvent.click(screen.getByRole('button', { name: en.essayStudio.finishToday }))
    await tick(10)
    expect(puts()).toHaveLength(1)
    expect(onClose).toHaveBeenCalled()
  })

  it('has every key in Spanish too', () => {
    const keys = (o: object, p = ''): string[] => Object.entries(o).flatMap(([k, v]) =>
      typeof v === 'object' ? keys(v, `${p}${k}.`) : [`${p}${k}`])
    expect(keys(es.essayStudio).sort()).toEqual(keys(en.essayStudio).sort())
    expect(en.essayStudio.promise).toBe('Your ideas. Your words. Bede helps you make them stronger.')
    expect(JSON.stringify(en.essayStudio)).not.toMatch(/classical(?! writing practice)/i)
  })
})

describe('signing out with a save still being sent', () => {
  it('sends the last words before the server is told', async () => {
    const order: string[] = []
    const slowly = (body: unknown) => {
      const res = json(body)
      return { ok: true, status: 200, json: () => new Promise((r) => setTimeout(() => r(res.json()), 300)) } as unknown as Response
    }
    onPut = async (_u, i) => {
      const { version, text } = JSON.parse(String(i!.body))
      order.push(text)
      await new Promise((r) => setTimeout(r, 500))
      return slowly({ version: version + 1, updated_at: 'now', persistence: 'saved' })
    }
    // The app's own wrapper (GlobalAuthInterceptor) tracks every request.
    vi.stubGlobal('fetch', (url: string, init?: RequestInit) => {
      if (url.endsWith('/auth/logout')) { order.push('signed out'); return Promise.resolve(json({ success: true })) }
      const request = fetchMock(url, init)
      trackRequest(request)
      return request
    })
    useSessionStore.setState({ token: 'tok', role: 'child' })
    await open()
    fireEvent.change(screen.getByLabelText('Your essay'), { target: { value: 'First' } })
    await tick(AUTOSAVE_DELAY_MS + 10)
    fireEvent.change(screen.getByLabelText('Your essay'), { target: { value: 'First and last words' } })
    useSessionStore.getState().logout()
    cleanup()
    await tick(5000)
    expect(order).toEqual(['First', 'First and last words', 'signed out'])
  })
})
