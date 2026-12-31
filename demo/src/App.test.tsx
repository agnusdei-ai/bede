/**
 * Regression coverage for a real bug found while investigating a report
 * that the "Privacy Notice" link on the entry screen did nothing when
 * pressed: `<Trans i18nKey="codeScreen.privacyNotice" components={{ link:
 * <a .../> }} />` used `link` as its custom tag name — which collides with
 * `<link>`, a real, void HTML element (`<link rel="stylesheet">`). Trans's
 * underlying string parser treats any tag name matching a known HTML void
 * element as self-closing regardless of the custom component it's mapped
 * to, so "Privacy Notice" rendered as plain text AFTER an empty, invisible
 * anchor/button rather than as its children — visible, but never actually
 * inside the clickable element. Confirmed via a real browser DOM
 * inspection before fixing (innerHTML showed `<button ...></button>Privacy
 * Notice`, text and element as unrelated siblings), not just reasoning
 * about it. Renamed to `privacyLink` (not a reserved element name) fixes
 * it; this test guards against it regressing back to a colliding name.
 */
import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const { fetchAvailableLocales } = vi.hoisted(() => ({
  fetchAvailableLocales: vi.fn(),
}))

vi.mock('./api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./api')>()
  return { ...actual, fetchAvailableLocales }
})

import { CodeScreen } from './App'
import i18n from './i18n'

beforeEach(() => {
  fetchAvailableLocales.mockResolvedValue([])
  localStorage.clear()
})

afterEach(() => {
  cleanup()
  i18n.changeLanguage('en')
})

describe('CodeScreen privacy notice link', () => {
  it('renders "Privacy Notice" as the CONTENT of the clickable element, not as trailing sibling text', async () => {
    await act(async () => {
      render(<CodeScreen onLoggedIn={vi.fn()} />)
    })

    const privacyButton = screen.getByRole('button', { name: 'Privacy Notice' })
    expect(privacyButton).toBeTruthy()
    // The bug specifically left the button empty with "Privacy Notice" as
    // a sibling text node right after it — asserting on textContent alone
    // wouldn't catch that (it reads across sibling boundaries too), so
    // check the element's own direct content instead.
    expect(privacyButton.textContent).toBe('Privacy Notice')
  })

  it('opens the consent modal for review when pressed, even after consent was already given', async () => {
    localStorage.setItem('bede-demo-consent-v3', 'true')

    await act(async () => {
      render(<CodeScreen onLoggedIn={vi.fn()} />)
    })

    // Already consented — modal shouldn't be showing on load.
    expect(screen.queryByText('Before you begin')).toBeNull()

    const privacyButton = screen.getByRole('button', { name: 'Privacy Notice' })
    await act(async () => {
      privacyButton.click()
    })

    expect(screen.getByText('Before you begin')).toBeTruthy()
  })
})

describe('ConsentModal localization', () => {
  it('renders the Spanish consent text and links to the Spanish Privacy Notice when the session locale is es', async () => {
    await i18n.changeLanguage('es')

    await act(async () => {
      render(<CodeScreen onLoggedIn={vi.fn()} />)
    })

    expect(screen.getByText('Antes de comenzar')).toBeTruthy()
    // Bullet text must render as actual content, not orphaned sibling text
    // outside its <strong> — the same failure class as the privacyLink bug
    // above, guarded here since these bullets also use Trans with a custom
    // components map.
    expect(
      screen.getByText((_, node) => node?.textContent === 'No guardamos su conversación en una base de datos, pero empresas de IA la reciben. Lo que usted o su estudiante escriben, los dibujos y las fotos de la lección, y el nombre y el grado que usted indique se envían a OpenAI (o, si no está disponible, a Mistral o Anthropic) para que Bede pueda responder. El audio del micrófono se envía a OpenAI para convertirlo en texto, y las fotos de exámenes de Practice Coach van solo a OpenAI, después de que usted lo acepte. Esas empresas pueden conservar lo que reciben por un tiempo, según sus propios términos. Una copia del chat queda en esta pestaña del navegador hasta que usted la cierre o cierre la sesión.')
    ).toBeTruthy()

    const privacyLink = screen.getByRole('link', { name: /Aviso de Privacidad/ })
    expect(privacyLink.getAttribute('href')).toBe('/privacy.es.html')
  })

  it('links to the English Privacy Notice when the session locale is en', async () => {
    await i18n.changeLanguage('en')

    await act(async () => {
      render(<CodeScreen onLoggedIn={vi.fn()} />)
    })

    const privacyLink = screen.getByRole('link', { name: /Read the full Privacy Notice/ })
    expect(privacyLink.getAttribute('href')).toBe('/privacy.html')
  })
})
