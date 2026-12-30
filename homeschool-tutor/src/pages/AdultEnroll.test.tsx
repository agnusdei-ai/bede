import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({
  fetchAdultStatus: vi.fn(), enrolPasskey: vi.fn(), startAuthenticator: vi.fn(), finishAuthenticator: vi.fn(),
}))
vi.mock('../services/adultAuth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../services/adultAuth')>()), ...api,
}))
vi.mock('../services/webauthn', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../services/webauthn')>()), webauthnSupported: () => true,
}))

import i18n from '../i18n'
import { AdultAuthError } from '../services/adultAuth'
import AdultEnroll from './AdultEnroll'

const KIT = 'aaaa-bbbb-cccc-dddd-eeee-9f3a'
const open = (hash: string) => {
  window.history.replaceState(null, '', `/adult-enroll${hash}`)
  return render(<MemoryRouter><AdultEnroll /></MemoryRouter>)
}
const type = (label: string | RegExp, value: string) =>
  fireEvent.change(screen.getByLabelText(label), { target: { value } })
const button = (name: string | RegExp) => screen.getByRole('button', { name }) as HTMLButtonElement
// The Kit comes one task at a time: why, keep a copy, then check it.
const next = async () => fireEvent.click(await screen.findByRole('button', { name: 'Continue' }))

beforeEach(() => {
  Object.values(api).forEach(fn => fn.mockReset())
  api.fetchAdultStatus.mockResolvedValue({ passkeys_available: true, methods: [], enrolled: false })
  api.enrolPasskey.mockResolvedValue({ kit: KIT, id: '3FA2B1', replaced: false })
})
afterEach(async () => { cleanup(); await i18n.changeLanguage('en') })

describe('AdultEnroll', () => {
  it('takes the link out of the address bar', async () => {
    open('#ticket=abc')
    await waitFor(() => expect(window.location.hash).toBe(''))
  })

  it('needs a matching PIN, then shows the Recovery Kit once and asks to prove it was kept', async () => {
    open('#ticket=abc')
    const setUp = await screen.findByRole('button', { name: 'Yes, set it up' }) as HTMLButtonElement
    type('PIN', '482915')
    type('PIN again', '482916')
    expect(setUp.disabled).toBe(true)
    type('PIN again', '482915')
    fireEvent.click(setUp)
    await screen.findByRole('button', { name: 'Continue' })
    expect(screen.queryByTestId('recovery-kit')).toBeNull()
    await next()
    expect(screen.getByTestId('recovery-kit').textContent).toBe(KIT)
    expect(screen.getByText('Kit ID: 3FA2B1')).toBeTruthy()
    expect(button('Save a copy')).toBeTruthy()
    expect(api.enrolPasskey).toHaveBeenCalledWith('abc', '482915', false)
    await next()
    expect(screen.queryByTestId('recovery-kit')).toBeNull()
    expect(button('I saved it').disabled).toBe(true)
    type(/last two groups/, KIT.slice(-4))
    expect(button('I saved it').disabled).toBe(true)
    type(/last two groups/, KIT.replace(/-/g, '').slice(-8).toLowerCase())
    fireEvent.click(button('I saved it'))
    expect(screen.getByText('You are set up.')).toBeTruthy()
    expect(screen.queryByTestId('recovery-kit')).toBeNull()
  })

  it('can be declined, with the cost stated', async () => {
    open('#ticket=abc')
    await screen.findByRole('button', { name: 'Yes, set it up' })
    type('PIN', '482915')
    type('PIN again', '482915')
    fireEvent.click(button('Yes, set it up'))
    await screen.findByRole('button', { name: 'Continue' })
    expect(screen.getByText(/Without it, your backups cannot be opened/)).toBeTruthy()
    expect(screen.queryByText(/Keep your previous Recovery Kit/)).toBeNull()
    await next()
    await next()
    fireEvent.click(button('Continue without saving it'))
    expect(screen.getByText('You are set up.')).toBeTruthy()
  })

  it('goes straight to done when the family keeps their Kit', async () => {
    api.enrolPasskey.mockResolvedValue({ kit: '', id: '', replaced: false })
    open('#ticket=abc&pin=current')
    await screen.findByRole('button', { name: 'Yes, set it up' })
    type('Your Bede PIN', '482915')
    fireEvent.click(button('Yes, set it up'))
    expect(await screen.findByText('You are set up.')).toBeTruthy()
    expect(screen.queryByTestId('recovery-kit')).toBeNull()
  })

  it('says to keep the previous Kit when this one replaces it', async () => {
    api.enrolPasskey.mockResolvedValue({ kit: KIT, id: '3FA2B1', replaced: true })
    open('#ticket=abc&pin=current')
    await screen.findByRole('button', { name: 'Yes, set it up' })
    type('Your Bede PIN', '482915')
    fireEvent.click(button('Yes, set it up'))
    await screen.findByRole('button', { name: 'Continue' })
    expect(screen.getByText(/backups made before this replacement still need it/)).toBeTruthy()
  })

  it('asks for the current PIN when the link came by email', async () => {
    open('#ticket=abc&pin=current')
    await screen.findByRole('button', { name: 'Yes, set it up' })
    expect(screen.queryByLabelText('PIN again')).toBeNull()
    type('Your Bede PIN', '482915')
    fireEvent.click(button('Yes, set it up'))
    await next()
    expect(screen.getByTestId('recovery-kit')).toBeTruthy()
    expect(api.enrolPasskey).toHaveBeenCalledWith('abc', '482915', true)
  })

  it('sets up with an authenticator app', async () => {
    api.startAuthenticator.mockResolvedValue({ secret: 'JBSWY3DP', otpauth_uri: 'otpauth://totp/x' })
    api.finishAuthenticator.mockResolvedValue({ kit: KIT, id: '3FA2B1', replaced: false })
    open('#ticket=abc')
    await screen.findByRole('button', { name: 'Yes, set it up' })
    type('PIN', '482915')
    type('PIN again', '482915')
    fireEvent.click(button('No, or I’m not sure'))
    // The code to scan comes first; the long key only when asked for.
    expect(await screen.findByRole('img', { name: /QR code to scan/ })).toBeTruthy()
    expect(screen.queryByText('JBSWY3DP')).toBeNull()
    fireEvent.click(button('Can’t scan it? Type a key instead'))
    expect(screen.getByText('JBSWY3DP')).toBeTruthy()
    type('Authenticator code', '123456')
    fireEvent.click(button('Confirm'))
    await next()
    expect(screen.getByTestId('recovery-kit')).toBeTruthy()
    expect(api.finishAuthenticator).toHaveBeenCalledWith('abc', '482915', '123456')
  })

  it('says what a new PIN and app replace when sign-in is already set up', async () => {
    api.fetchAdultStatus.mockResolvedValue({
      passkeys_available: true, methods: ['authenticator_and_pin'], enrolled: true })
    api.startAuthenticator.mockResolvedValue({ secret: 'JBSWY3DP', otpauth_uri: 'otpauth://totp/x' })
    open('#ticket=abc')
    expect(await screen.findByText(/now replaces the old one/)).toBeTruthy()
    expect(screen.getByText(/stops the first one from working for every adult.*That keeps their app working/)).toBeTruthy()
    type('PIN', '482915')
    type('PIN again', '482915')
    fireEvent.click(button('No, or I’m not sure'))
    await screen.findByRole('img', { name: /QR code to scan/ })
    expect(screen.getByText(/stops the first one from working for every adult/)).toBeTruthy()
  })

  it('leaves the PIN line out when the link keeps the current PIN', async () => {
    api.fetchAdultStatus.mockResolvedValue({
      passkeys_available: false, methods: ['authenticator_and_pin'], enrolled: true })
    open('#ticket=abc&pin=current')
    expect(await screen.findByText(/stops the first one from working for every adult/)).toBeTruthy()
    expect(screen.queryByText(/now replaces the old one/)).toBeNull()
    expect(screen.queryByText(/That keeps their app working/)).toBeNull()
  })

  it('warns about nothing the first time', async () => {
    open('#ticket=abc')
    await screen.findByRole('button', { name: 'Yes, set it up' })
    expect(screen.queryByText(/replaces the old one|stops the first one/)).toBeNull()
  })

  it('says a used link is used, in Spanish too', async () => {
    api.enrolPasskey.mockRejectedValue(new AdultAuthError('This link is invalid', 401))
    await i18n.changeLanguage('es')
    open('#ticket=abc')
    await screen.findByRole('button', { name: 'Sí, configurarlo' })
    type('PIN', '482915')
    type('Repita el PIN', '482915')
    fireEvent.click(button('Sí, configurarlo'))
    expect((await screen.findByRole('alert')).textContent).toMatch(/ya se usó o venció/)
  })
})
