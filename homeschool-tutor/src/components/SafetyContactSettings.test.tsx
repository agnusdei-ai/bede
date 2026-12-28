/** SafetyContactSettings.tsx: both parents, what the child calls them, and an honest word about email. */
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const { fetchSafetyContacts, saveSafetyContacts } = vi.hoisted(() => ({ fetchSafetyContacts: vi.fn(), saveSafetyContacts: vi.fn() }))
vi.mock('../services/api', async (importOriginal) => ({
  ...(await importOriginal<typeof import('../services/api')>()), fetchSafetyContacts, saveSafetyContacts,
}))

import i18n from '../i18n'
import SafetyContactSettings from './SafetyContactSettings'

const NONE = { first_email: '', first_called: '', second_email: '', second_called: '', email_works: false }
const BOTH = { first_email: 'a@example.test', first_called: 'Mom', second_email: 'b@example.test', second_called: 'Dad', email_works: true }

beforeEach(() => { i18n.changeLanguage('en'); fetchSafetyContacts.mockReset(); saveSafetyContacts.mockReset() })
afterEach(cleanup)

describe('SafetyContactSettings', () => {
  it('says plainly when there is no second person and when email cannot be sent', async () => {
    fetchSafetyContacts.mockResolvedValue(NONE)
    render(<SafetyContactSettings token="t" />)
    expect(await screen.findByText(/Please add a second person/)).toBeTruthy()
    expect(screen.getByText(/Bede cannot write to anyone/)).toBeTruthy()
  })

  it('saves both parents', async () => {
    fetchSafetyContacts.mockResolvedValue(NONE)
    saveSafetyContacts.mockResolvedValue(BOTH)
    render(<SafetyContactSettings token="t" />)
    await screen.findByText(/Please add a second person/)
    fireEvent.change(screen.getByLabelText('Your email'), { target: { value: 'a@example.test' } })
    fireEvent.click(screen.getByText('Save'))
    expect(await screen.findByText('Saved.')).toBeTruthy()
    expect(saveSafetyContacts.mock.calls[0][1]).toEqual({ first_email: 'a@example.test', first_called: '', second_email: '', second_called: '' })
    expect((screen.getByLabelText('What your child calls them') as HTMLInputElement).value).toBe('Dad')
    expect(screen.queryByText(/Please add a second person/)).toBeNull()
  })

  it("shows the server's reason, or a plain failure", async () => {
    fetchSafetyContacts.mockResolvedValue(BOTH)
    saveSafetyContacts.mockRejectedValueOnce(new Error('The two parents need different email addresses.')).mockRejectedValueOnce(new Error(''))
    render(<SafetyContactSettings token="t" />)
    await screen.findByDisplayValue('Mom')
    fireEvent.click(screen.getByText('Save'))
    expect(await screen.findByText(/different email addresses/)).toBeTruthy()
    fireEvent.click(screen.getByText('Save'))
    expect(await screen.findByText(/did not save/)).toBeTruthy()
  })

  it('cannot save over contacts it could not load', async () => {
    fetchSafetyContacts.mockRejectedValue(new Error('down'))
    render(<SafetyContactSettings token="t" />)
    await waitFor(() => expect(fetchSafetyContacts).toHaveBeenCalled())
    expect((screen.getByText('Save') as HTMLButtonElement).disabled).toBe(true)
  })
})
