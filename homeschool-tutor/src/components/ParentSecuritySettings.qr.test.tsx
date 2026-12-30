import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, it, vi } from 'vitest'
import '../i18n'
import ParentSecuritySettings from './ParentSecuritySettings'

vi.mock('../services/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../services/api')>()),
  fetchMfaStatus: vi.fn().mockResolvedValue({ webauthn_available: false, security_keys: [], totp_enabled: false, recovery_secret: null }),
  enrollTotp: vi.fn().mockResolvedValue({ secret: 'JBSWY3DP', otpauth_uri: 'otpauth://totp/x' }),
}))
afterEach(cleanup)

it('shows a code to scan, and the long key only when asked', async () => {
  render(<MemoryRouter><ParentSecuritySettings token="t" /></MemoryRouter>)
  fireEvent.click(screen.getByText(/Security keys & authenticator app/))
  fireEvent.click(await screen.findByText('+ Enable authenticator app'))
  expect(await screen.findByRole('img', { name: /QR code to scan/ })).toBeTruthy()
  expect(screen.queryByText('JBSWY3DP')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: /Type a key instead/ }))
  expect(screen.getByText('JBSWY3DP')).toBeTruthy()
})
