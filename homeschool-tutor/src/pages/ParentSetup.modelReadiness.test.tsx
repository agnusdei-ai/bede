/**
 * The system-status strip must not read as "all good" while Bede cannot
 * reach its model: "DB connected" alone was green with Ollama stopped.
 * GET /admin/status's `model` (services/model_readiness.py) drives it, and
 * while the model is not answering the page asks again on its own.
 */
import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router'
import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'

const m = vi.hoisted(() => ({ fetchSystemStatus: vi.fn() }))

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>()
  return {
    ...actual,
    listPodConfigs: vi.fn().mockResolvedValue([]),
    savePodConfigs: vi.fn(),
    fetchChildPins: vi.fn().mockResolvedValue({}),
    fetchHouseholdConsent: vi.fn().mockResolvedValue({
      needs_consent: false, install_ack: true, notice_hash: 'h', notice_version: '1', notice_text: '', students: [],
    }),
    fetchSystemStatus: m.fetchSystemStatus,
    isFeedbackEnabled: vi.fn().mockResolvedValue(false),
  }
})
vi.mock('../services/voiceApi', () => ({ listVoiceProfiles: vi.fn().mockResolvedValue([]) }))

import ParentSetup from './ParentSetup'

function status(model?: Record<string, unknown>) {
  return {
    voice_profiles_enrolled: 0, student_names: [], locale: 'en', encryption: 'AES', key_storage: 'db',
    audit_log: 'on', usage: { estimated_cost_usd: 0 }, license: null,
    ...(model ? { model: { reason: null, since: null, checked_at: null, failures: 0, ...model } } : {}),
  }
}

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear()
  act(() => {
    useSessionStore.getState().logout()
    useSessionStore.getState().setAuth('parent-token', 'parent')
  })
})
afterEach(() => { cleanup(); vi.clearAllMocks(); vi.useRealTimers(); sessionStorage.clear() })

describe('ParentSetup model readiness', () => {
  it('says the model is not answering, in amber, not green', async () => {
    m.fetchSystemStatus.mockResolvedValue(status({ state: 'not_ready', reason: 'model_server_unreachable', failures: 3 }))
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    const line = await screen.findByText(i18n.t('parentSetup.modelNotAnswering'))
    const strip = line.closest('div')!
    expect(strip.className).toContain('amber')
    expect(strip.className).not.toContain('green')
  })

  it('names a missing model separately from a server that does not answer', async () => {
    m.fetchSystemStatus.mockResolvedValue(status({ state: 'not_ready', reason: 'model_missing' }))
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    expect(await screen.findByText(i18n.t('parentSetup.modelMissing'))).toBeTruthy()
    expect(screen.queryByText(i18n.t('parentSetup.modelNotAnswering'))).toBeNull()
  })

  it('shows the model answering when it is ready', async () => {
    m.fetchSystemStatus.mockResolvedValue(status({ state: 'ready' }))
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    expect(await screen.findByText(i18n.t('parentSetup.modelReady'))).toBeTruthy()
  })

  it('says nothing about the model for an older server or a cloud model', async () => {
    m.fetchSystemStatus.mockResolvedValue(status())
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    await screen.findByText(i18n.t('parentSetup.dbConnected'))
    for (const key of ['modelReady', 'modelNotAnswering', 'modelMissing', 'modelChecking', 'modelFallback']) {
      expect(screen.queryByText(i18n.t(`parentSetup.${key}`))).toBeNull()
    }
  })

  it('asks again while the model is down, and turns green once it answers', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    m.fetchSystemStatus
      .mockResolvedValueOnce(status({ state: 'not_ready', reason: 'model_server_unreachable' }))
      .mockResolvedValue(status({ state: 'ready' }))
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    await screen.findByText(i18n.t('parentSetup.modelNotAnswering'))
    await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })
    expect(await screen.findByText(i18n.t('parentSetup.modelReady'))).toBeTruthy()
    const calls = m.fetchSystemStatus.mock.calls.length
    // Ready: no more rechecks.
    await act(async () => { await vi.advanceTimersByTimeAsync(90_000) })
    expect(m.fetchSystemStatus.mock.calls.length).toBe(calls)
  })

  it('keeps asking after a failed recheck, so a blip cannot leave the strip amber', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    m.fetchSystemStatus
      .mockResolvedValueOnce(status({ state: 'not_ready', reason: 'model_server_unreachable' }))
      .mockRejectedValueOnce(new Error('network'))
      .mockResolvedValue(status({ state: 'ready' }))
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    await screen.findByText(i18n.t('parentSetup.modelNotAnswering'))
    await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })
    await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })
    expect(await screen.findByText(i18n.t('parentSetup.modelReady'))).toBeTruthy()
  })

  it('says lessons are using the backup provider when the local model is down', async () => {
    m.fetchSystemStatus.mockResolvedValue(status({ state: 'fallback', reason: 'model_server_unreachable' }))
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    const line = await screen.findByText(i18n.t('parentSetup.modelFallback'))
    expect(line.closest('div')!.className).toContain('amber')
    expect(screen.queryByText(i18n.t('parentSetup.modelNotAnswering'))).toBeNull()
  })
})
