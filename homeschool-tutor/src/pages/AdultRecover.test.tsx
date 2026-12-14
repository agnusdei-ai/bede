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
const enrolled = { enrolled: true, methods: ['passkey', 'authenticator_and_pin'], passkeys_available: true, email_recovery: true }
const click = async (name: string) => fireEvent.click(await screen.findByRole('button', { name }))
const submit = () => screen.getByRole('button', { name: 'Continue' }) as HTMLButtonElement

beforeEach(() => {
  Object.values(api).forEach(fn => fn.mockReset())
  api.fetchAdultStatus.mockResolvedValue(enrolled)
  api.recover.mockResolvedValue('https://bede.local/adult-enroll#ticket=new')
})
afterEach(cleanup)

const FINGERPRINT = 'This device unlocks with my fingerprint, face or passcode'
const CODE = 'My phone with the authenticator app'
const KIT = 'My Recovery Kit (the code I wrote down)'

describe('AdultRecover', () => {
  it.each([
    [FINGERPRINT, null, null, { fingerprint: true }],
    [CODE, 'Authenticator code', '123456', { code: '123456' }],
    [KIT, 'Recovery Kit', 'aaaa-9f3a', { recovery_kit: 'aaaa-9f3a' }],
  ])('asks one question at a time: %s', async (choice, field, value, factor) => {
    open()
    await click('Yes')
    await click(choice)
    expect(submit().disabled).toBe(true)
    fireEvent.change(screen.getByLabelText('PIN'), { target: { value: '482915' } })
    if (field) fireEvent.change(screen.getByLabelText(field), { target: { value } })
    fireEvent.click(submit())
    expect(await screen.findByText('landed #ticket=new')).toBeTruthy()
    expect(api.recover).toHaveBeenCalledWith('482915', factor)
  })

  it('offers a way on when refused', async () => {
    api.recover.mockRejectedValue(new AdultAuthError('no', 401))
    open()
    await click('Yes')
    await click(FINGERPRINT)
    fireEvent.change(screen.getByLabelText('PIN'), { target: { value: '000000' } })
    fireEvent.click(submit())
    expect((await screen.findByRole('alert')).textContent).toMatch(/did not work/)
    await click('Get help on the Bede computer')
    expect(screen.getByText(/double-click the file named bede-sign-in-help/)).toBeTruthy()
  })

  it.each([
    ['no PIN', ['No, or I’m not sure']],
    ['nothing left', ['Yes', 'None of these']],
  ])('%s ends at help, with the emailed link', async (_name, path) => {
    api.emailSetupLink.mockResolvedValue(undefined)
    open()
    for (const step of path) await click(step)
    await click('Send the link')
    await waitFor(() => expect(api.emailSetupLink).toHaveBeenCalled())
    await click('Go back')
    expect(screen.queryByRole('button', { name: 'Send the link' })).toBeNull()
  })

  it('before setup, goes straight to how to get a setup link', async () => {
    api.fetchAdultStatus.mockResolvedValue({ ...enrolled, enrolled: false, methods: [] })
    open()
    await screen.findByRole('button', { name: 'Send the link' })
    expect(screen.queryByRole('button', { name: 'Yes' })).toBeNull()
  })
})
