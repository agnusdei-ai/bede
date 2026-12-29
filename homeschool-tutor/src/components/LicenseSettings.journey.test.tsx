import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import LicenseSettings from './LicenseSettings'

const api = vi.hoisted(() => ({
  fetchLicenseStatus: vi.fn(),
  applyLicenseKey: vi.fn(),
}))
vi.mock('../services/api', async (original) => ({
  ...await original<typeof import('../services/api')>(),
  ...api,
}))

const expired = {
  tier: 'trial',
  licensee: 'Sample Pilot',
  seats: 25,
  unlimited_learners: false,
  location_id: null,
  expires: '2026-10-01',
  is_expired: true,
  days_remaining: -18,
  problem: 'Pilot expired; request a replacement code',
}

beforeEach(() => {
  vi.resetAllMocks()
  api.fetchLicenseStatus.mockResolvedValue(expired)
})
afterEach(() => cleanup())

async function openCard() {
  render(<LicenseSettings token="sample-parent-token" />)
  const header = await screen.findByRole('button', { name: /License/ })
  // Expired license cards automatically open via their urgency effect.
  // Wait for that effect instead of clicking (which would collapse it).
  await screen.findByPlaceholderText('eyJ...')
  return header
}

describe('pilot license error and recovery journeys', () => {
  it('renders the signed cutoff in Central time', async () => {
    api.fetchLicenseStatus.mockResolvedValue({ ...expired, expires_at: '2026-03-31T18:30:00.000Z' })
    await openCard()
    expect(screen.getByText(/Trial ended.*1:30:00 PM CDT/)).toBeTruthy()
  })

  it('shows expired entitlement status instead of claiming the pilot is active', async () => {
    await openCard()
    expect(screen.getByText(/Expired 2026-10-01/)).toBeTruthy()
    expect(screen.getByText(/request a replacement code/)).toBeTruthy()
  })

  it("shows a timed trial's end in this computer's own time, not its UTC date", async () => {
    const end = '2027-01-24T01:00:00+00:00'
    api.fetchLicenseStatus.mockResolvedValue({
      ...expired, expires: '2027-01-24', expires_at: end, is_expired: false, days_remaining: 1, problem: null,
    })
    await openCard()
    const local = new Date(end).toLocaleString(undefined, { dateStyle: 'long', timeStyle: 'short' })
    const line = screen.getByText(/^Trial ends/).textContent!.replace(/\s/g, ' ')
    const central = new Date(end).toLocaleString('en-US', { timeZone: 'America/Chicago', timeZoneName: 'short' })
    expect(line).toBe(`Trial ends ${central} (${local} local time) (1 day left).`.replace(/\s/g, ' '))
  })

  it("does not call a paid key's end its renewal date", async () => {
    api.fetchLicenseStatus.mockResolvedValue({
      ...expired, tier: 'core', expires: '2028-02-08', is_expired: false, days_remaining: 5, problem: null,
    })
    await openCard()
    expect(screen.getByText(/^This key works until 2028-02-08 \(5 days left\)\. .*renewal date is on your membership page\.$/)).toBeTruthy()
    expect(screen.queryByText(/Renews by/)).toBeNull()
  })

  it('renders a human-readable invalid activation error and preserves the input', async () => {
    api.applyLicenseKey.mockRejectedValue(new Error('That license key is not valid: signature verification failed'))
    await openCard()
    fireEvent.change(screen.getByPlaceholderText('eyJ...'), { target: { value: 'invalid-sample-code' } })
    fireEvent.click(screen.getByRole('button', { name: 'Apply' }))
    await screen.findByText(/signature verification failed/)
    expect(screen.getByPlaceholderText('eyJ...')).toHaveProperty('value', 'invalid-sample-code')
    expect(screen.queryByText('[object Object]')).toBeNull()
  })

  it('allows retry with a renewed mock entitlement and clears the prior error', async () => {
    api.applyLicenseKey.mockRejectedValueOnce(new Error('Activation code expired'))
      .mockResolvedValueOnce({ ...expired, is_expired: false, days_remaining: 40, expires: '2026-12-01', problem: null })
    await openCard()
    const input = screen.getByPlaceholderText('eyJ...')
    fireEvent.change(input, { target: { value: 'expired-sample' } })
    fireEvent.click(screen.getByRole('button', { name: 'Apply' }))
    await screen.findByText('Activation code expired')
    fireEvent.change(input, { target: { value: 'renewed-sample' } })
    fireEvent.click(screen.getByRole('button', { name: 'Apply' }))
    await screen.findByText(/License applied/)
    await waitFor(() => expect(screen.queryByText('Activation code expired')).toBeNull())
    expect(api.applyLicenseKey).toHaveBeenCalledWith('sample-parent-token', 'renewed-sample')
  })
})
