import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'
import '../i18n'
import LocalRecords from './LocalRecords'

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

it('keeps the name out of URLs and downloads only on request', async () => {
  const fetcher = vi.fn().mockResolvedValue(Response.json({
    student_name: 'Aster', counts: { lessons: 1 }, tables: { lessons: [{ title: 'Fractions' }] },
  }))
  vi.stubGlobal('fetch', fetcher)
  const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
  const blob = vi.fn(() => 'blob:local')
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = blob
    static revokeObjectURL = vi.fn()
  })
  render(<LocalRecords token="test-parent" />)
  const input = screen.getByRole('textbox')
  fireEvent.change(input, { target: { value: 'Aster' } })
  fireEvent.click(screen.getByText('View records'))
  await screen.findByText(/Fractions/)
  expect(fetcher).toHaveBeenCalledWith(expect.stringMatching(/\/pod\/records\/review$/), expect.objectContaining({
    method: 'POST', cache: 'no-store', body: JSON.stringify({ student_name: 'Aster' }),
  }))
  expect(click).not.toHaveBeenCalled()
  fireEvent.click(screen.getByText('Download JSON'))
  expect(click).toHaveBeenCalledOnce()
  expect(blob).toHaveBeenCalledOnce()
  fireEvent.change(input, { target: { value: 'Birch' } })
  expect(screen.queryByText(/Fractions/)).toBeNull()
  fireEvent.click(screen.getByText('View records'))
  await screen.findByRole('alert')
  expect(screen.queryByText('Download JSON')).toBeNull()
})
