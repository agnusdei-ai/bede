import { cleanup, render, screen } from '@testing-library/react'
import { readFileSync } from 'node:fs'
import { afterEach, describe, expect, it } from 'vitest'
import i18n from '../i18n'
import ModelServerNotice from './ModelServerNotice'

const old = { installed: '0.34.1', minimum: '0.35.0', update_needed: true }

afterEach(() => { cleanup(); void i18n.changeLanguage('en') })

describe('ModelServerNotice', () => {
  it.each(['en', 'es'])('names both versions, says lessons go on, and gives the next step (%s)', async (lang) => {
    await i18n.changeLanguage(lang)
    render(<ModelServerNotice status={old} />)
    const text = screen.getByTestId('model-server-notice').textContent ?? ''
    expect(text).toContain('0.34.1')
    expect(text).toContain('0.35.0')
    expect(text).toContain('ollama.com/download')
    expect(text).toMatch(lang === 'es' ? /las lecciones siguen funcionando/ : /Lessons keep working/)
    expect(text).not.toContain('{{')
  })

  it.each([undefined, null, { ...old, update_needed: false }])('shows nothing when there is nothing to do: %o', (status) => {
    const { container } = render(<ModelServerNotice status={status} />)
    expect(container.innerHTML).toBe('')
  })

  it('is given the status Setup already loads', () => {
    const setup = readFileSync('src/pages/ParentSetup.tsx', 'utf8')
    expect(setup).toContain('<ModelServerNotice status={systemStatus?.model_server} />')
  })
})
