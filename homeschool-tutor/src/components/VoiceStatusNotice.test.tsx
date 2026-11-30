import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import '../i18n'
import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import VoiceStatusNotice from './VoiceStatusNotice'

const answer = (body: unknown, status = 200) =>
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: status === 200, status, json: async () => body }))

afterEach(() => { cleanup(); vi.unstubAllGlobals(); void i18n.changeLanguage('en') })

describe('VoiceStatusNotice', () => {
  it.each([
    [{ configured: true, where: 'local' }, 'local'],
    [{ configured: true, where: 'cloud' }, 'cloud'],
    [{ configured: false, where: null }, 'none'],
    [{ configured: false, where: null, reason: 'not_set_up' }, 'none'],
    [{ configured: false, where: null, reason: 'off' }, 'off'],
    [{ configured: true, where: 'local', available: false }, 'down'],
    [{ configured: true, where: 'local', available: true }, 'local'],
  ] as const)('explains where Bede speaks: %o', async (body, key) => {
    answer(body)
    render(<VoiceStatusNotice token="tok" />)
    const card = await screen.findByTestId('voice-status')
    expect(card.dataset.voice).toBe(key)
    expect(card.textContent).toContain(en.voiceStatus[key].what)
    expect(card.textContent).toContain(en.voiceStatus[key].next)
    expect(fetch).toHaveBeenCalledWith('/api/tutor/voice', expect.anything())
  })

  it.each([
    [{ configured: false, where: null }],
    [{ configured: false, where: null, reason: 'off' }],
    [{ configured: true, where: 'local', available: false }],
  ])('tells a parent Bede goes on without speaking and never uses another voice: %o', async (body) => {
    answer(body)
    render(<VoiceStatusNotice token="tok" />)
    const text = (await screen.findByTestId('voice-status')).textContent ?? ''
    expect(text).toMatch(/(never uses|does not use) (another|the browser's voice or any other) voice/)
    expect(text).toMatch(/on screen/)
  })

  it('shows nothing when the status cannot be read', async () => {
    answer({}, 404)
    const { container } = render(<VoiceStatusNotice token="tok" />)
    await waitFor(() => expect(fetch).toHaveBeenCalled())
    expect(container.innerHTML).toBe('')
  })

  it('has every line in Spanish too', () => {
    expect(es.voiceStatus.title).not.toBe(en.voiceStatus.title)
    for (const k of ['local', 'cloud', 'none', 'off', 'down'] as const) {
      for (const part of ['what', 'next'] as const) {
        expect(es.voiceStatus[k][part]).toBeTruthy()
        expect(es.voiceStatus[k][part]).not.toBe(en.voiceStatus[k][part])
      }
    }
  })

  it('"not set up" and "not answering right now" read differently, each with its own next step', () => {
    expect(en.voiceStatus.none.what).not.toBe(en.voiceStatus.down.what)
    // No voice set up: the next step is the local voice or text-first, and
    // never an OpenAI key (owner ruling 2026-11-30, docs/DECISIONS.md entry
    // 46: a product install is local-only for voice).
    expect(en.voiceStatus.none.next).toMatch(/TTS_PROVIDER=local/)
    expect(en.voiceStatus.none.next).toMatch(/work fully on screen/)
    expect(en.voiceStatus.none.what).toMatch(/no local voice is set up/)
    expect(en.voiceStatus.none.what).toMatch(/never sends what it says to a cloud voice/)
    for (const locale of [en, es]) {
      for (const part of ['what', 'next'] as const) {
        expect(locale.voiceStatus.none[part]).not.toMatch(/OPENAI|OpenAI/)
      }
    }
    // Turning speech off on purpose is its own state, not a setup gap.
    expect(en.voiceStatus.off.what).toMatch(/turned off/)
    expect(en.voiceStatus.off.next).toMatch(/TTS_PROVIDER=none/)
    expect(en.voiceStatus.down.next).toMatch(/checks again/)
  })

  it('the local voice is Bede\'s own voice, and the cloud voice is the public demo\'s alone', () => {
    // Owner rulings 2026-11-30 (docs/DECISIONS.md entry 46): an installed
    // Bede speaks in its local voice by default and never in a cloud voice.
    // (This replaced a test that pinned the cloud voice as "the usual one"
    // and the local voice as an optional test voice.)
    expect(en.voiceStatus.local.what).toMatch(/its own voice, which runs on this computer/)
    expect(en.voiceStatus.local.what).not.toMatch(/optional|Piper|testing/i)
    expect(en.voiceStatus.local.next).toMatch(/TTS_PROVIDER=none/)
    expect(en.voiceStatus.cloud.what).not.toMatch(/usual voice/)
    expect(en.voiceStatus.cloud.what).toMatch(/public demo/)
    for (const locale of [en, es]) {
      expect(JSON.stringify(locale.voiceStatus)).not.toMatch(/Piper/)
    }
  })
})
