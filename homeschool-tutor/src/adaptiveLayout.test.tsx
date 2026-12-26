/**
 * The app is one build that adapts to the space it has: a phone either way
 * up, a tablet, a laptop or a desktop, at the in-app text size up to 200%.
 * jsdom does no layout, so the rendering itself is measured in real Chromium
 * by scripts/adaptive_layout_check.cjs (run by hand; see docs/DEVELOPMENT.md).
 * These pin the classes that make it work, on the real components.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from './i18n'
import { useSessionStore } from './store/sessionStore'

vi.mock('./services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./services/api')>()
  return {
    ...actual,
    fetchHouseholdConsent: vi.fn().mockResolvedValue({
      needs_consent: false, install_ack: true, notice_hash: 'h', notice_version: '1', notice_text: '', students: [],
    }),
    fetchSystemStatus: vi.fn().mockResolvedValue({
      voice_profiles_enrolled: 0, student_names: [], locale: 'en', encryption: 'AES', key_storage: 'db',
      audit_log: 'on', usage: { estimated_cost_usd: 0 }, license: null,
    }),
    isFeedbackEnabled: vi.fn().mockResolvedValue(false),
    listPodConfigs: vi.fn().mockResolvedValue([]),
  }
})
vi.mock('./services/voiceApi', () => ({ listVoiceProfiles: vi.fn().mockResolvedValue([]) }))

import ParentSetup from './pages/ParentSetup'
import SubjectDrawer from './components/SubjectDrawer'
import type { SessionConfig } from './types'
import Sandbox from './pages/Sandbox'

const ROOT = resolve(__dirname, '..')

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear()
  act(() => {
    useSessionStore.getState().logout()
    useSessionStore.getState().setAuth('parent-token', 'parent')
  })
})
afterEach(cleanup)

describe('one build, every screen', () => {
  it('has a touch screen variant for finger-sized targets', () => {
    const config = readFileSync(resolve(ROOT, 'tailwind.config.js'), 'utf8')
    expect(config).toMatch(/touch:\s*\{\s*raw:\s*'\(any-pointer: coarse\)'\s*\}/)
  })

  it('lets a fieldset shrink instead of pushing the page sideways', () => {
    const css = readFileSync(resolve(ROOT, 'src/index.css'), 'utf8')
    expect(css).toMatch(/fieldset\s*\{\s*min-width:\s*0;\s*\}/)
  })
})

describe('Parent settings cards', () => {
  // A title plus a status chip ran 24px off a phone at 200% text.
  it.each(['AIProviderSettings', 'AgenticLoopInsights', 'DeviceSettings', 'LicenseSettings'])(
    '%s lets its title and status chip wrap',
    (name) => {
      const src = readFileSync(resolve(ROOT, `src/components/${name}.tsx`), 'utf8')
      expect(src).toContain('className="w-full flex items-center justify-between gap-2 px-5 py-4 text-left"')
      expect(src).toContain('<span className="flex flex-wrap items-center gap-2 min-w-0 text-sm font-semibold text-gray-800">')
      expect(src).not.toContain('className="w-full flex items-center justify-between px-5 py-4"')
    },
  )
})

describe("Today's Plan drawer", () => {
  it('has a named, finger-sized close button', () => {
    const config = { student_name: 'Sample', grade: '3', grade_stage: '3-5', subjects: ['mathematics'], session_cap_minutes: 120 } as SessionConfig
    render(<SubjectDrawer open onClose={() => {}} subjects={['mathematics']} completed={[]} currentSubject="mathematics" config={config} onNext={() => {}} />)
    const close = screen.getByRole('button', { name: i18n.t('moreMenu.close') })
    expect(close.className).toContain('min-w-[44px]')
    expect(close.className).toContain('min-h-[44px]')
  })
})

describe('Ask Bede header', () => {
  it('keeps its buttons clear of the floating text-size button, at 44px', () => {
    render(<MemoryRouter><Sandbox /></MemoryRouter>)
    const header = document.querySelector('header')!
    expect(header.className).toContain('pr-16')
    expect(screen.getByRole('button', { name: /Sandbox settings/ }).className).toContain('min-h-[44px]')
    for (const name of ['Mute Bede', 'Back to Pod Dashboard']) {
      const button = screen.getByRole('button', { name })
      expect(button.className).toContain('min-w-[44px]')
      expect(button.className).toContain('min-h-[44px]')
    }
  })
})

describe('Parent Setup', () => {
  async function renderSetup() {
    render(<MemoryRouter><ParentSetup /></MemoryRouter>)
    await screen.findByRole('combobox', { name: i18n.t('parentSetup.grade') })
  }

  it('lets the setting rows wrap a control under its label on a narrow screen', async () => {
    await renderSetup()
    // Session length: the minutes box goes under the text rather than off the side.
    const minutes = screen.getByText(i18n.t('parentSetup.sessionLength')).closest('div')!.parentElement!
    expect(minutes.className).toContain('flex-wrap')
    // Term outcomes: both term selects wrap and may shrink.
    const term = screen.getByText(i18n.t('parentSetup.termMasteryOutcomes')).closest('div')!.parentElement!
    expect(term.className).toContain('flex-wrap')
    const selects = term.querySelectorAll('select')
    expect(selects.length).toBe(2)
    expect(selects[0].parentElement!.className).toContain('flex-wrap')
    expect(selects[0].parentElement!.className).not.toContain('shrink-0')
  })

  it('gives touch screens 44px chips, subject cards and links', async () => {
    await renderSetup()
    fireEvent.click(screen.getByText(i18n.t('parentSetup.sessionContextOptional')))
    const chip = screen.getAllByRole('button').find((b) => b.textContent?.startsWith('+ '))!
    expect(chip.className).toContain('touch:min-h-[44px]')
    expect(screen.getByText(i18n.t('parentSetup.sessionContextOptional')).closest('button')!.className).toContain('touch:min-h-[44px]')
    expect(screen.getByText(i18n.t('subjects.mathematics')).closest('button')!.className).toContain('touch:min-h-[44px]')
    expect(screen.getByRole('button', { name: i18n.t('parentSetup.logOut') }).className).toContain('touch:min-h-[44px]')
  })

  it('keeps Log out clear of the floating text-size button', async () => {
    await renderSetup()
    const header = screen.getByRole('button', { name: i18n.t('parentSetup.logOut') }).parentElement!
    expect(header.className).toContain('pr-14')
  })
})
