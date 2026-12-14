import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const api = vi.hoisted(() => ({ fetchAdultStatus: vi.fn(), recover: vi.fn(), emailSetupLink: vi.fn() }))
vi.mock('../services/adultAuth', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../services/adultAuth')>()), ...api,
}))
vi.mock('../services/webauthn', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../services/webauthn')>()), webauthnSupported: () => true,
}))

import { AdultAuthError } from '../services/adultAuth'
import '../i18n'
import AdultRecover from './AdultRecover'

const Landed = () => <p>landed {useLocation().hash}</p>
const open = () => render(
  <MemoryRouter initialEntries={['/adult-recover']}>
    <Routes>
      <Route path="/adult-recover" element={<AdultRecover />} />
      <Route path="/adult-enroll" element={<Landed />} />
    </Routes>
  </MemoryRouter>,
)
const enrolled = { enrolled: true, methods: ['passkey'], passkeys_available: true, email_recovery: true }
const submit = () => screen.getByRole('button', { name: 'Continue' }) as HTMLButtonElement

beforeEach(() => {
  Object.values(api).forEach(fn => fn.mockReset())
  api.fetchAdultStatus.mockResolvedValue(enrolled)
  api.recover.mockResolvedValue('https://bede.local/adult-enroll#ticket=new')
})
afterEach(cleanup)

describe('AdultRecover', () => {
  it.each([
    ['Fingerprint or face', null, { fingerprint: true }],
    ['Authenticator code', '123456', { code: '123456' }],
    ['Recovery Kit', 'aaaa-9f3a', { recovery_kit: 'aaaa-9f3a' }],
  ])('takes the PIN with %s', async (choice, value, factor) => {
    open()
    fireEvent.click(await screen.findByRole('radio', { name: choice }))
    expect(submit().disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('PIN'), { target: { value: '482915' } })
    if (value) fireEvent.change(screen.getByLabelText(choice, { selector: '#adult-factor' }), { target: { value } })
    fireEvent.click(submit())
    expect(await screen.findByText('landed #ticket=new')).toBeTruthy()
    expect(api.recover).toHaveBeenCalledWith('482915', factor)
  })

  it('stays put and says so when refused', async () => {
    api.recover.mockRejectedValue(new AdultAuthError('no', 401))
    open()
    fireEvent.click(await screen.findByRole('radio', { name: 'Fingerprint or face' }))
    fireEvent.change(screen.getByLabelText('PIN'), { target: { value: '000000' } })
    fireEvent.click(submit())
    expect((await screen.findByRole('alert')).textContent).toMatch(/did not work/)
  })

  it('offers the emailed link and the command on the computer', async () => {
    api.emailSetupLink.mockResolvedValue(undefined)
    open()
    fireEvent.click(await screen.findByRole('button', { name: 'Send the link' }))
    await waitFor(() => expect(api.emailSetupLink).toHaveBeenCalled())
    expect(screen.getByText(/python -m scripts.adult_enrol_link/)).toBeTruthy()
  })

  it('before setup, offers only the ways to get a setup link', async () => {
    api.fetchAdultStatus.mockResolvedValue({ ...enrolled, enrolled: false, methods: [] })
    open()
    await screen.findByRole('button', { name: 'Send the link' })
    expect(screen.queryByLabelText('PIN')).toBeNull()
  })
})
