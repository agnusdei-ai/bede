import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const { fetchSandboxPageRoute, readSandboxPages } = vi.hoisted(() => ({
  fetchSandboxPageRoute: vi.fn(),
  readSandboxPages: vi.fn(),
}))

vi.mock('../services/api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../services/api')>()
  return { ...actual, fetchSandboxPageRoute, readSandboxPages }
})

import SandboxPages from './SandboxPages'

const file = () => new File(['%PDF-'], 'pages.pdf', { type: 'application/pdf' })
const pick = (files: File[]) => fireEvent.change(screen.getByLabelText('Add pages'), { target: { files } })

async function open(route: { local_available: boolean; cloud_provider: string | null }, pin = '111222') {
  fetchSandboxPageRoute.mockResolvedValue(route)
  const onAttach = vi.fn()
  render(<SandboxPages token="t" sandboxPin={pin} attached={null} onAttach={onAttach} onRemove={vi.fn()} />)
  await waitFor(() => expect((screen.getByLabelText('Add pages') as HTMLInputElement).disabled).toBe(false))
  return onAttach
}

beforeEach(() => {
  fetchSandboxPageRoute.mockReset()
  readSandboxPages.mockReset().mockResolvedValue({ text: 'The water cycle.', pages_read: 2 })
})
afterEach(cleanup)

describe('Ask Bede page uploads', () => {
  it('reads pages on the local model with no cloud box', async () => {
    const onAttach = await open({ local_available: true, cloud_provider: 'openai' })
    expect(screen.queryByRole('checkbox')).toBeNull()
    pick([file()])
    await waitFor(() => expect(onAttach).toHaveBeenCalledWith({ text: 'The water cycle.', count: 2, cloudConsent: false }))
    expect(readSandboxPages.mock.calls[0][1]).toMatchObject({ sandbox_pin: '111222', cloud_consent: false })
  })

  it('sends nothing to a cloud provider until the parent ticks the box', async () => {
    const onAttach = await open({ local_available: false, cloud_provider: 'openai' })
    pick([file()])
    expect(await screen.findByRole('alert')).toBeTruthy()
    expect(readSandboxPages).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('checkbox'))
    pick([file()])
    await waitFor(() => expect(onAttach).toHaveBeenCalled())
    expect(readSandboxPages.mock.calls[0][1].cloud_consent).toBe(true)
  })

  it('asks for the PIN first and refuses more than six files', async () => {
    await open({ local_available: true, cloud_provider: null }, '')
    pick([file()])
    expect((await screen.findByRole('alert')).textContent).toMatch(/PIN/)
    cleanup()
    await open({ local_available: true, cloud_provider: null })
    pick(Array.from({ length: 7 }, file))
    expect((await screen.findByRole('alert')).textContent).toMatch(/up to 6 files/)
    expect(readSandboxPages).not.toHaveBeenCalled()
  })
})
