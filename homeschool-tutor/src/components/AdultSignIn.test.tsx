import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({ signInWithPasskey: vi.fn(), signInWithCode: vi.fn() }))
vi.mock('../services/adultAuth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../services/adultAuth')>()), ...api,
}))
vi.mock('../services/webauthn', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../services/webauthn')>()), webauthnSupported: () => true,
}))

import AdultSignIn from './AdultSignIn'

const signedIn = vi.fn()
const open = (methods: ('passkey' | 'authenticator_and_pin')[]) => render(
  <MemoryRouter>
    <AdultSignIn status={{ enrolled: true, methods, passkeys_available: true, email_recovery: false }}
      locale="es" onSignedIn={signedIn} />
  </MemoryRouter>,
)

beforeEach(() => { Object.values(api).forEach(fn => fn.mockReset()); signedIn.mockReset() })
afterEach(cleanup)

describe('AdultSignIn', () => {
  it('signs in with a passkey, with no password field anywhere', async () => {
    api.signInWithPasskey.mockResolvedValue('tok')
    const { container } = open(['passkey'])
    expect(container.querySelector('input[type="password"]')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: /Sign in with Touch ID/ }))
    await waitFor(() => expect(signedIn).toHaveBeenCalledWith('tok'))
    expect(api.signInWithPasskey).toHaveBeenCalledWith('es')
  })

  it('signs in with the PIN and an authenticator code', async () => {
    api.signInWithCode.mockResolvedValue('tok2')
    open(['authenticator_and_pin'])
    fireEvent.change(screen.getByLabelText('PIN'), { target: { value: '482915' } })
    fireEvent.change(screen.getByLabelText('Authenticator code'), { target: { value: '123456' } })
    fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
    await waitFor(() => expect(signedIn).toHaveBeenCalledWith('tok2'))
    expect(api.signInWithCode).toHaveBeenCalledWith('482915', '123456', 'es')
  })
})
