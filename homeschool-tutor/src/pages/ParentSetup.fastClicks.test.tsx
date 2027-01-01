/**
 * Every subject a parent picks is kept, however quickly the clicks arrive.
 * Each click used to work from the page as last drawn, so clicks that landed
 * before it redrew replaced one another and only the last was saved.
 */
import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { MemoryRouter } from 'react-router'
import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'

vi.mock('../services/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../services/api')>()),
  listPodConfigs: vi.fn().mockResolvedValue([]),
  fetchChildPins: vi.fn().mockResolvedValue({}),
  fetchHouseholdConsent: vi.fn().mockResolvedValue(null),
  fetchSystemStatus: vi.fn().mockRejectedValue(new Error('not needed here')),
  isFeedbackEnabled: vi.fn().mockResolvedValue(false),
}))
vi.mock('../services/voiceApi', () => ({ listVoiceProfiles: vi.fn().mockResolvedValue([]) }))

import ParentSetup from './ParentSetup'

beforeEach(() => {
  i18n.changeLanguage('en')
  act(() => useSessionStore.getState().setAuth('parent-token', 'parent'))
})
afterEach(() => cleanup())

it('keeps every subject when several clicks arrive before the page redraws', async () => {
  render(<MemoryRouter><ParentSetup /></MemoryRouter>)
  const subject = (name: RegExp) => screen.getAllByRole('button', { name }).find((b) => b.hasAttribute('aria-pressed'))!
  const picks = [/^Latin/, /^Greek/, /^Logic/]
  await screen.findAllByRole('button', { name: /^Latin/ })
  expect(picks.map((n) => subject(n).getAttribute('aria-pressed'))).toEqual(['false', 'false', 'false'])
  act(() => picks.map(subject).forEach((b) => b.click()))
  expect(picks.map((n) => subject(n).getAttribute('aria-pressed'))).toEqual(['true', 'true', 'true'])
})
