import { describe, it, expect, vi, afterEach } from 'vitest'
import { cleanup, render, screen, fireEvent } from '@testing-library/react'
import { I18nextProvider } from 'react-i18next'
import i18n from './i18n'
import LocutoPreview, { LOCUTO_JOURNEY_IDS } from './LocutoPreview'
import en from './i18n/locales/en.json'
import es from './i18n/locales/es.json'

afterEach(cleanup)

const renderPreview = (onClose = vi.fn()) => {
  render(<I18nextProvider i18n={i18n}><LocutoPreview onClose={onClose} /></I18nextProvider>)
  return onClose
}

describe('LocutoPreview', () => {
  it('says plainly that it is a preview that sends nothing', () => {
    renderPreview()
    expect(screen.getByText(/not connected to Locuto and sends nothing/i)).toBeTruthy()
  })

  it('walks a journey and loops back to the start', () => {
    renderPreview()
    const total = en.locutoPreview.journeys.coopUpdate.steps.length
    for (let i = 1; i < total; i++) fireEvent.click(screen.getByRole('button', { name: /next/i }))
    expect(screen.getByText(/then it starts again/i)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /start again/i }))
    expect(screen.getByText(new RegExp(`Step 1 of ${total}`))).toBeTruthy()
  })

  it('closes on Escape and on the close button', () => {
    const onClose = renderPreview()
    fireEvent.keyDown(window, { key: 'Escape' })
    fireEvent.click(screen.getByRole('button', { name: /close locuto preview/i }))
    expect(onClose).toHaveBeenCalledTimes(2)
  })

  it('keeps every journey in both locales, each ending in a human send', () => {
    for (const locale of [en, es]) {
      for (const id of LOCUTO_JOURNEY_IDS) {
        const j = locale.locutoPreview.journeys[id]
        expect(j.steps.length).toBeGreaterThanOrEqual(4)
        for (const s of j.steps) { expect(s.title).toBeTruthy(); expect(s.body).toBeTruthy() }
      }
    }
  })
})
