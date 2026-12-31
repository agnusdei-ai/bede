import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { encode } from 'uqr'
import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'
import { isThisComputerOnly } from '../utils/thisComputerOnly'
import PodDashboard from './PodDashboard'

// jsdom's own page is at localhost, exactly like a parent at the Bede computer.
const { fetchTabletAddress } = vi.hoisted(() => ({ fetchTabletAddress: vi.fn() }))
vi.mock('../services/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../services/api')>()),
  fetchNarrationAssessments: vi.fn().mockResolvedValue([]),
  fetchLearnerProfile: vi.fn().mockResolvedValue(null),
  fetchTabletAddress,
}))
vi.mock('../hooks/useParentName', () => ({ useParentName: () => [''] }))

const LINK = 'https://192.168.1.20/session?student=Ana%20Mar%C3%ADa'
const writeText = vi.fn().mockResolvedValue(undefined)

beforeEach(() => {
  void i18n.changeLanguage('en')
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
  act(() => {
    useSessionStore.getState().setAuth('parent-token', 'parent')
    useSessionStore.getState().setPodStudents([{ student_name: 'Ana María', grade: '4', grade_stage: '3-5', subjects: ['history'] } as SessionConfig])
  })
})
afterEach(() => { cleanup(); vi.clearAllMocks(); sessionStorage.clear() })

const show = () => {
  render(<MemoryRouter><PodDashboard /></MemoryRouter>)
  fireEvent.click(screen.getByRole('button', { name: 'Show QR Code for Tablet' }))
}

it('draws and copies the home address, never localhost', async () => {
  fetchTabletAddress.mockResolvedValue('https://192.168.1.20')
  show()
  const svg = await screen.findByRole('img', { name: /opens Ana María's lesson/ })
  const dark = encode(LINK, { ecc: 'M', border: 4 }).data.flat().filter(Boolean).length
  expect(svg.querySelector('path')!.getAttribute('d')!.match(/M/g)).toHaveLength(dark)
  expect(screen.getByText(/http:\/\/192\.168\.1\.20\/trust/)).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Copy Link for Tablet' }))
  await waitFor(() => expect(writeText).toHaveBeenCalledWith(LINK))
})

it('says so instead of drawing a code no tablet can open', async () => {
  fetchTabletAddress.mockResolvedValue(null)
  show()
  expect(await screen.findByText(/doesn't know this computer's address/)).toBeTruthy()
  expect(screen.queryByRole('img', { name: /lesson/ })).toBeNull()
})

it('knows which addresses only this computer opens', () => {
  for (const h of ['localhost', '127.0.0.1', '[::1]', 'x.localhost']) expect(isThisComputerOnly(h)).toBe(true)
  for (const h of ['192.168.1.20', 'bede.school.org', 'localhost.school.org']) expect(isThisComputerOnly(h)).toBe(false)
})
