/**
 * The voice speed control (VoiceSpeedControl.tsx): three buttons a child can
 * read in English or Spanish, the chosen one marked, each at least 44px.
 * Its real layout at phone widths and large text was measured in Chromium
 * (see the pull request); jsdom evaluates no CSS.
 */
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import VoiceSpeedControl from './VoiceSpeedControl'
import { MORE_ITEM_ATTR } from './MoreMenu'
import { resetVoiceSpeedForTests } from '../hooks/useVoiceSpeed'

beforeEach(() => { localStorage.clear(); resetVoiceSpeedForTests() })
afterEach(async () => { cleanup(); localStorage.clear(); resetVoiceSpeedForTests(); await i18n.changeLanguage('en') })

const group = (label: string) => screen.getByRole('group', { name: label })

describe('VoiceSpeedControl', () => {
  for (const [lang, copy] of [['en', en], ['es', es]] as const) {
    it(`names the group and each speed by its own word in ${lang}`, async () => {
      await i18n.changeLanguage(lang)
      render(<VoiceSpeedControl />)
      const g = group(copy.voiceSpeed.label)
      const buttons = within(g).getAllByRole('button')
      expect(buttons.map((b) => b.textContent)).toEqual([copy.voiceSpeed.slow, copy.voiceSpeed.normal, copy.voiceSpeed.faster])
      within(g).getByRole('button', { name: copy.voiceSpeed.slow })
      within(g).getByRole('button', { name: copy.voiceSpeed.normal })
      within(g).getByRole('button', { name: copy.voiceSpeed.faster })
      // The title (what TouchTitles shows on a tap) says what it does.
      expect(buttons.map((b) => b.getAttribute('title'))).toEqual([
        copy.voiceSpeed.slowHint, copy.voiceSpeed.normalHint, copy.voiceSpeed.fasterHint,
      ])
    })
  }

  it('shows Normal as chosen until the child picks another, then marks that one', () => {
    render(<VoiceSpeedControl />)
    const g = group(en.voiceSpeed.label)
    const pressed = () => within(g).getAllByRole('button').filter((b) => b.getAttribute('aria-pressed') === 'true').map((b) => b.textContent)
    expect(pressed()).toEqual([en.voiceSpeed.normal])
    fireEvent.click(within(g).getByRole('button', { name: en.voiceSpeed.slow }))
    expect(pressed()).toEqual([en.voiceSpeed.slow])
    expect(localStorage.getItem('bede-voice-speed')).toBe('slow')
    fireEvent.click(within(g).getByRole('button', { name: en.voiceSpeed.faster }))
    expect(pressed()).toEqual([en.voiceSpeed.faster])
    expect(localStorage.getItem('bede-voice-speed')).toBe('faster')
  })

  it('every button is a 44px target, a picture with no name of its own, and a More menu row', () => {
    render(<VoiceSpeedControl />)
    for (const b of within(group(en.voiceSpeed.label)).getAllByRole('button')) {
      expect(b.className).toContain('min-h-[44px]')
      expect(b.className).toContain('min-w-[44px]')
      expect(b.hasAttribute(MORE_ITEM_ATTR)).toBe(true)
      expect(b.querySelector('svg')?.getAttribute('aria-hidden')).toBe('true')
      expect(b.hasAttribute('aria-label')).toBe(false)
    }
  })

  it('shows no numbers, only words', () => {
    render(<VoiceSpeedControl />)
    expect(screen.getByTestId('voice-speed-control').textContent).not.toMatch(/\d/)
  })
})
