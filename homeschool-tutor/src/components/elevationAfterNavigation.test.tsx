/**
 * Signing in and moving between pages must not remove the confirmation
 * prompt. GlobalAuthInterceptor re-wrapped window.fetch on every route change
 * (react-router's navigate changes identity), restoring the fetch it first
 * captured and dropping ElevationPrompt's wrapper with it.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { MemoryRouter, useNavigate } from 'react-router'
import { afterEach, describe, expect, it, vi } from 'vitest'
import '../i18n'
import { useSessionStore } from '../store/sessionStore'
import ElevationPrompt from './ElevationPrompt'
import GlobalAuthInterceptor from './GlobalAuthInterceptor'

function Move() {
  const navigate = useNavigate()
  return <button type="button" onClick={() => navigate('/setup')}>move</button>
}

afterEach(() => {
  cleanup()
  useSessionStore.setState({ token: null, role: null })
  vi.unstubAllGlobals()
})

describe('the confirmation prompt after navigating', () => {
  it('still appears, and asks without a password when none is used', async () => {
    const refused = () => new Response(
      JSON.stringify({ detail: { elevation_required: true, passwordless: true } }), { status: 403 })
    vi.stubGlobal('fetch', vi.fn(async () => refused()))
    render(
      <MemoryRouter>
        <GlobalAuthInterceptor />
        <ElevationPrompt />
        <Move />
      </MemoryRouter>,
    )
    act(() => useSessionStore.setState({ token: 'tok', role: 'parent' }))
    fireEvent.click(screen.getByText('move'))
    act(() => { void window.fetch('/api/admin/audit') })
    expect(await screen.findByText('Confirm it is you')).toBeTruthy()
    expect(screen.queryByLabelText('Password')).toBeNull()
  })
})
