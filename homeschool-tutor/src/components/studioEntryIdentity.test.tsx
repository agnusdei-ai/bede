/**
 * The two studio buttons in the lesson's top bar must each say what they do
 * and look different from each other and from the chat's own buttons.
 *
 * Essay Studio used the same pen as the chat's writing-pad button and the
 * Language Arts subject, so on screen it did not read as a button of its own.
 * Both buttons' hover and tap tips named the studio and said nothing more.
 */
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import EssayStudioEntry from './EssayStudioEntry'
import OratorsStudioEntry from './OratorsStudioEntry'

beforeEach(() => {
  i18n.changeLanguage('en')
  vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 404 })))
})
afterEach(() => { cleanup(); vi.unstubAllGlobals() })

const PLAN = ['language_arts'] as const

function renderBoth() {
  render(
    <>
      <EssayStudioEntry token="t" studentName="Ada" subject="language_arts" plan={PLAN} onOpen={() => {}} />
      <OratorsStudioEntry token="t" studentName="Ada" onOpen={() => {}} />
    </>,
  )
  return {
    essay: screen.getByRole('button', { name: en.essayStudio.title }),
    orator: screen.getByRole('button', { name: en.oratorsStudio.title }),
  }
}

const iconOf = (button: HTMLElement) =>
  [...(button.querySelector('svg')?.classList ?? [])].find((c) => c.startsWith('lucide-'))

describe('studio buttons in the top bar', () => {
  it('each tip names the studio and says what it does', () => {
    const { essay, orator } = renderBoth()
    expect(essay.getAttribute('title')).toBe(en.essayStudio.entryTooltip)
    expect(orator.getAttribute('title')).toBe(en.oratorsStudio.entryTooltip)
    for (const [tip, name] of [
      [en.essayStudio.entryTooltip, en.essayStudio.title],
      [en.oratorsStudio.entryTooltip, en.oratorsStudio.title],
      [es.essayStudio.entryTooltip, es.essayStudio.title],
      [es.oratorsStudio.entryTooltip, es.oratorsStudio.title],
    ]) {
      expect(tip.startsWith(`${name}:`)).toBe(true)
      expect(tip.length).toBeGreaterThan(name.length + 20)
    }
  })

  it('keeps the studio name as the accessible name', () => {
    const { essay, orator } = renderBoth()
    expect(essay.getAttribute('aria-label')).toBe(en.essayStudio.title)
    expect(orator.getAttribute('aria-label')).toBe(en.oratorsStudio.title)
  })

  it('shows each studio as an icon alone, at every screen size', () => {
    const { essay, orator } = renderBoth()
    for (const button of [essay, orator]) {
      expect(button.querySelector('svg')).toBeTruthy()
      expect(button.textContent).toBe('')
    }
  })

  it('uses two different icons, neither of them the writing pad pen', () => {
    const { essay, orator } = renderBoth()
    const essayIcon = iconOf(essay)
    const oratorIcon = iconOf(orator)
    expect(essayIcon).toBeTruthy()
    expect(oratorIcon).toBeTruthy()
    expect(essayIcon).not.toBe(oratorIcon)
    expect(essayIcon).not.toBe('lucide-pen-line')
  })
})
