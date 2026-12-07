import { describe, expect, it, vi, afterEach } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import MasteryTraceSettings from './MasteryTraceSettings'

type Status = { enabled: boolean; source: string; show_card: boolean; available: boolean }

function serve(initial: Status) {
  let state = initial
  const calls: { method: string; url: string; body?: string }[] = []
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET'
    calls.push({ method, url, body: init?.body as string | undefined })
    if (method === 'PUT') state = { ...state, enabled: JSON.parse(init!.body as string).enabled, source: 'adult', show_card: false }
    if (method === 'POST') state = { ...state, show_card: false }
    return new Response(JSON.stringify(state))
  }))
  return calls
}

afterEach(() => { cleanup(); vi.unstubAllGlobals() })

describe('the checked-work card', () => {
  it('asks once on an installation that never chose, with nothing chosen for the adult', async () => {
    serve({ enabled: false, source: 'not_chosen', show_card: true, available: true })
    render(<MasteryTraceSettings token="t" />)
    await screen.findByTestId('mastery-trace-card')
    expect(screen.queryByRole('switch')).toBeNull()
    const text = screen.getByTestId('mastery-trace-explanation').textContent ?? ''
    for (const key of ['whatIsSaved', 'whereToSee', 'howToTurnOff', 'whatRemains'] as const) {
      expect(text).toContain(en.masteryTraceSetting[key])
    }
    expect(screen.getByTestId('mastery-trace-card').textContent).toContain(en.masteryTraceSetting.cardIntro)
  })

  it('"Not now" hides the card, starts nothing, and leaves the switch', async () => {
    const calls = serve({ enabled: false, source: 'not_chosen', show_card: true, available: true })
    render(<MasteryTraceSettings token="t" />)
    fireEvent.click(await screen.findByText(en.masteryTraceSetting.notNow))
    const toggle = await screen.findByRole('switch')
    expect((toggle as HTMLInputElement).checked).toBe(false)
    expect(calls.some((c) => c.method === 'PUT')).toBe(false)
    expect(calls.some((c) => c.method === 'POST' && c.url.endsWith('/household/mastery-trace/dismiss'))).toBe(true)
  })

  it('yes turns it on, and the switch can turn it off again', async () => {
    const calls = serve({ enabled: false, source: 'not_chosen', show_card: true, available: true })
    render(<MasteryTraceSettings token="t" />)
    fireEvent.click(await screen.findByText(en.masteryTraceSetting.yes))
    const toggle = await screen.findByRole('switch')
    await waitFor(() => expect((toggle as HTMLInputElement).checked).toBe(true))
    fireEvent.click(toggle)
    await waitFor(() => expect((screen.getByRole('switch') as HTMLInputElement).checked).toBe(false))
    expect(calls.filter((c) => c.method === 'PUT').map((c) => JSON.parse(c.body!).enabled)).toEqual([true, false])
  })

  it('shows the switch, not the card, once the installer answered', async () => {
    serve({ enabled: true, source: 'installer', show_card: false, available: true })
    render(<MasteryTraceSettings token="t" />)
    expect(((await screen.findByRole('switch')) as HTMLInputElement).checked).toBe(true)
    expect(screen.queryByTestId('mastery-trace-card')).toBeNull()
  })

  it('renders nothing where the trace is not available (the public demo)', async () => {
    serve({ enabled: false, source: 'public_demo', show_card: false, available: false })
    const { container } = render(<MasteryTraceSettings token="t" />)
    await waitFor(() => expect((fetch as unknown as { mock: { calls: unknown[] } }).mock.calls.length).toBe(1))
    expect(container.textContent).toBe('')
  })

  it('says it controls only the additional records, in both languages', () => {
    expect(en.masteryTraceSetting.cardIntro).toContain('usual lesson records and mastery carry on')
    const keys = (o: object, p = ''): string[] => Object.entries(o).flatMap(([k, v]) =>
      typeof v === 'object' && v ? keys(v, `${p}${k}.`) : [`${p}${k}`])
    expect(keys(es.masteryTraceSetting).sort()).toEqual(keys(en.masteryTraceSetting).sort())
  })
})
