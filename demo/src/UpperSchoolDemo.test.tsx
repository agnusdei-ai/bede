import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  fetchAvailableLocales: vi.fn().mockResolvedValue([]),
  generateDemoCode: vi.fn().mockResolvedValue('123456'),
  loginWithCode: vi.fn().mockResolvedValue({ token: 'demo-test-token' }),
}))
vi.mock('./api', async (original) => ({
  ...await original<typeof import('./api')>(), ...mocks,
}))

import { CodeScreen } from './App'
import { DEMO_GRADES, generateDemoCode } from './api'
import i18n from './i18n'

beforeEach(() => {
  vi.clearAllMocks()
  localStorage.clear()
  sessionStorage.clear()
  localStorage.setItem('bede-demo-consent-v2', 'true')
})
afterEach(async () => {
  cleanup()
  await i18n.changeLanguage('en')
})

describe.each(['en', 'es'])('interactive upper-school selection in %s', (locale) => {
  it.each(['8', '9', '10', '11', '12'])('starts and remembers the selected Grade %s', async (grade) => {
    await i18n.changeLanguage(locale)
    const onLoggedIn = vi.fn()
    await act(async () => { render(<CodeScreen onLoggedIn={onLoggedIn} />) })
    const selector = document.getElementById('student-grade') as HTMLSelectElement
    expect(Array.from(selector.options).map(o => o.value)).toEqual(['', ...DEMO_GRADES])
    // Owner direction 2026-11-29: no line under Grade describing 9-12 as incomplete.
    expect(document.getElementById('demo-grade-help')).toBeNull()
    fireEvent.change(document.getElementById('student-name') as HTMLInputElement, { target: { value: 'Ada' } })
    fireEvent.change(selector, { target: { value: grade } })
    expect(selector.value).toBe(grade)
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: i18n.t('codeScreen.generateCode') }))
    })
    await waitFor(() => expect(onLoggedIn).toHaveBeenCalledWith('demo-test-token', '123456'))
    expect(generateDemoCode).toHaveBeenCalledWith('Ada', grade, '', '')
    expect(sessionStorage.getItem('bede-demo-grade')).toBe(grade)
    cleanup()
    await act(async () => { render(<CodeScreen onLoggedIn={vi.fn()} />) })
    expect((document.getElementById('student-grade') as HTMLSelectElement).value).toBe(grade)
  })
})

describe('the learner\'s name and grade are required', () => {
  it.each([
    ['', ''], ['Ada', ''], ['', '4'], ['   ', '4'],
  ])('does not start with name %j and grade %j', async (name, grade) => {
    const onLoggedIn = vi.fn()
    await act(async () => { render(<CodeScreen onLoggedIn={onLoggedIn} />) })
    fireEvent.change(document.getElementById('student-name') as HTMLInputElement, { target: { value: name } })
    if (grade) fireEvent.change(document.getElementById('student-grade') as HTMLSelectElement, { target: { value: grade } })
    await act(async () => {
      fireEvent.click(screen.getByRole('button', { name: i18n.t('codeScreen.generateCode') }))
    })
    expect(generateDemoCode).not.toHaveBeenCalled()
    expect(onLoggedIn).not.toHaveBeenCalled()
    expect(screen.getByText(i18n.t('codeScreen.requiredFields'))).toBeTruthy()
  })

  it('labels neither field optional and offers no default grade', async () => {
    await act(async () => { render(<CodeScreen onLoggedIn={vi.fn()} />) })
    for (const id of ['student-name', 'student-grade']) {
      const field = document.getElementById(id) as HTMLInputElement
      expect(field.required).toBe(true)
      expect(document.querySelector(`label[for="${id}"]`)?.textContent).not.toContain(i18n.t('codeScreen.optional'))
    }
    const blank = (document.getElementById('student-grade') as HTMLSelectElement).options[0]
    expect(blank.value).toBe('')
    expect(blank.disabled).toBe(true)
  })
})
