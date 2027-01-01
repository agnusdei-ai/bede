/**
 * The child's sign-in as the app mounts it: Login together with
 * GlobalAuthInterceptor, over a fake server, because the faults here were in
 * how the two (and the real api module) fit together.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import GlobalAuthInterceptor from '../components/GlobalAuthInterceptor'
import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'
import Login from './Login'

const LINK = '/?returnTo=%2Fsession%3Fstudent%3DSample%2520Learner'
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status })

let server: Record<string, () => Response>
let sent: { path: string; body: any; auth: string | null }[]

function Where() {
  const { pathname, search } = useLocation()
  return <output data-testid="where">{pathname + search}</output>
}
const where = () => screen.getByTestId('where').textContent

function show(path = '/') {
  render(
    <MemoryRouter initialEntries={[path]}>
      <GlobalAuthInterceptor />
      <Where />
      <Routes>
        <Route path="/" element={<Login />} />
        <Route path="*" element={null} />
      </Routes>
    </MemoryRouter>,
  )
}

/** Choose the child tab and send a PIN, in whichever language is showing. */
async function signIn(pin = '481937') {
  fireEvent.click(await screen.findByText(i18n.t('login.roleChild')))
  fireEvent.change(screen.getByLabelText(i18n.t('login.labelStudentPin')), { target: { value: pin } })
  await act(async () => { fireEvent.click(screen.getByText(i18n.t('login.submitChild'))) })
}
const logins = () => sent.filter((r) => r.path === '/api/auth/login').map((r) => r.body)

beforeEach(() => {
  sessionStorage.clear()
  useSessionStore.getState().logout()
  sent = []
  server = {
    '/api/auth/locales': () => json(200, { locales: [{ code: 'es', name: 'Spanish (Español)' }] }),
    '/api/auth/educator-mode': () => json(200, { enabled: false, shared_child_pin_disabled: false }),
    '/api/auth/adult/status': () => json(200, {
      enrolled: true, methods: ['passkey'], password: false, passkeys_available: true, email_recovery: false,
    }),
    '/api/auth/login': () => json(200, { access_token: 'child-tok', role: 'child' }),
    '/api/pod/configs/Sample%20Learner': () => json(200, { student_name: 'Sample Learner', voice_required: false }),
  }
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    sent.push({ path: url, body: typeof init?.body === 'string' ? JSON.parse(init.body) : undefined, auth: new Headers(init?.headers).get('Authorization') })
    return server[url]?.() ?? json(404, { detail: 'Not Found' })
  }))
})

afterEach(async () => {
  cleanup()
  vi.unstubAllGlobals()
  useSessionStore.getState().logout()
  await i18n.changeLanguage('en')
})

describe('a tablet no parent has assigned', () => {
  beforeEach(() => {
    server['/api/pod/configs/Sample%20Learner'] = () => json(403, { detail: 'Ask your parent or teacher to set up this device.' })
  })

  it('says to have it set up and stays on the sign-in form', async () => {
    show(LINK)
    await signIn()
    await screen.findByText(/Ask your parent or teacher to set up this device\./)
    expect(screen.getByText('Continue →')).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Start recording' })).toBeNull()
    expect(useSessionStore.getState().token).toBeNull()
  })

  it('lets the child in on the same form once a parent has assigned it', async () => {
    show(LINK)
    await signIn()
    await screen.findByText(/set up this device\./)
    server['/api/pod/configs/Sample%20Learner'] = () => json(200, { voice_required: false })
    await act(async () => { fireEvent.click(screen.getByText('Continue →')) })
    await waitFor(() => expect(where()).toBe('/session?student=Sample Learner'))
  })
})

describe('a wrong PIN on a tablet link', () => {
  it('keeps the child’s name for the next try', async () => {
    server['/api/auth/login'] = () => json(401, { detail: 'Invalid credentials' })
    show(LINK)
    await signIn('111222')
    await screen.findByText(/Check your name and PIN/)
    expect(where()).toBe(LINK)
    server['/api/auth/login'] = () => json(200, { access_token: 'child-tok', role: 'child' })
    await signIn()
    await waitFor(() => expect(where()).toBe('/session?student=Sample Learner'))
    expect(logins().map((b) => b.student_name)).toEqual(['Sample Learner', 'Sample Learner'])
  })
})

describe('a sign-in refused before the lesson on a tablet link', () => {
  const again = async () => {
    server['/api/pod/configs/Sample%20Learner'] = () => json(200, { voice_required: false })
    await signIn()
    await waitFor(() => expect(where()).toBe('/session?student=Sample Learner'))
    expect(logins().map((b) => b.student_name)).toEqual(['Sample Learner', 'Sample Learner'])
  }

  it('keeps the name when it is refused before the voice check', async () => {
    server['/api/pod/configs/Sample%20Learner'] = () => json(401, { detail: 'Token expired' })
    show(LINK)
    await signIn()
    await screen.findByText('Your sign-in ran out of time. Type your PIN again.')
    expect(where()).toBe(LINK)
    expect(screen.queryByRole('button', { name: 'Start recording' })).toBeNull()
    expect(useSessionStore.getState().token).toBeNull()
    await again()
  })

  it('keeps the name when it is refused during the voice check', async () => {
    server['/api/pod/configs/Sample%20Learner'] = () => json(200, { voice_required: true })
    show(LINK)
    await signIn()
    await screen.findByRole('button', { name: 'Start recording' })
    // The voice check's own request, answered by the server.
    server['/api/voice/verify'] = () => json(401, { detail: 'Token expired' })
    await act(async () => { await window.fetch('/api/voice/verify', { method: 'POST' }) })
    expect(where()).toBe(LINK)
    fireEvent.click(screen.getByRole('button', { name: 'Back to sign-in' }))
    await again()
  })
})

describe('no name typed', () => {
  it('asks for the name instead of checking the voice of nobody', async () => {
    show()
    await signIn()
    await screen.findByText('Type your name, then try again.')
    expect(screen.queryByRole('button', { name: 'Start recording' })).toBeNull()
    expect(useSessionStore.getState().token).toBeNull()
  })
})

describe('leaving the voice check', () => {
  beforeEach(() => {
    server['/api/pod/configs/Sample%20Learner'] = () => json(200, { voice_required: true })
  })

  it('goes back to the child’s form with the PIN cleared', async () => {
    show(LINK)
    await signIn()
    fireEvent.click(await screen.findByRole('button', { name: 'Back to sign-in' }))
    expect((screen.getByLabelText('Student PIN') as HTMLInputElement).value).toBe('')
    expect(useSessionStore.getState().token).toBeNull()
  })

  it('takes the parent to parent sign-in, and that opens Setup rather than the lesson', async () => {
    server['/api/auth/adult/status'] = () => json(200, { enrolled: false, methods: [], password: true, passkeys_available: true, email_recovery: false })
    show(LINK)
    await signIn()
    fireEvent.click(await screen.findByText(/Skip voice check/))
    server['/api/auth/login'] = () => json(410, { detail: 'Password sign-in is closed.' })
    fireEvent.change(screen.getByPlaceholderText('Parent password'), { target: { value: 'sample-value' } })
    fireEvent.click(screen.getByText('Approve Session'))
    fireEvent.click(await screen.findByRole('button', { name: 'Sign in as parent' }))
    server['/api/auth/login'] = () => json(200, { access_token: 'parent-tok', role: 'parent' })
    fireEvent.change(screen.getByLabelText('Parent Password'), { target: { value: 'sample-value' } })
    fireEvent.click(screen.getByText('Enter as Parent'))
    await waitFor(() => expect(where()).toBe('/setup'))
  })
})

describe('a sign-in that never reaches the lesson', () => {
  // Its own token: an earlier test's sign-out can still arrive on a busy computer.
  const ended = () => sent.filter((r) => r.path === '/api/auth/logout' && r.auth === 'Bearer never-used').length
  beforeEach(() => { server['/api/auth/login'] = () => json(200, { access_token: 'never-used', role: 'child' }) })

  it('is ended on the server when the tablet is not set up', async () => {
    server['/api/pod/configs/Sample%20Learner'] = () => json(403, { detail: 'not assigned' })
    show(LINK)
    await signIn()
    await waitFor(() => expect(ended()).toBe(1))
  })

  it('is not ended when the lesson opens', async () => {
    show(LINK)
    await signIn()
    await waitFor(() => expect(where()).toContain('/session'))
    await new Promise((r) => setTimeout(r, 200))
    expect(ended()).toBe(0)
  })
})

describe('while Bede is being updated', () => {
  const paused = (on: boolean) => { server['/api/auth/sign-in-state'] = () => json(200, { paused: on }) }

  it.each(['en', 'es'])('says so in plain words before anyone types (%s), and Try again brings the form back', async (lang) => {
    await i18n.changeLanguage(lang)
    paused(true)
    show(LINK)
    const said = await screen.findByText(i18n.t('login.pausedChild'))
    expect(said.textContent).not.toMatch(/\d|error|423/i)
    expect(screen.queryByText(i18n.t('login.roleChild'))).toBeNull()
    paused(false)
    await act(async () => { fireEvent.click(screen.getByText(i18n.t('login.pausedRetry'))) })
    expect(await screen.findByText(i18n.t('login.roleChild'))).toBeTruthy()
    expect(screen.queryByText(i18n.t('login.pausedChild'))).toBeNull()
  })

  it('speaks to an adult on the plain sign-in page', async () => {
    paused(true)
    show()
    expect(await screen.findByText(i18n.t('login.pausedAdult'))).toBeTruthy()
  })

  it('says the same when it starts after the page opened', async () => {
    show(LINK)
    await screen.findByText(i18n.t('login.roleChild'))
    paused(true)
    server['/api/auth/login'] = () => json(423, { detail: 'Bede is being updated.' })
    await signIn()
    expect(await screen.findByText(i18n.t('login.pausedChild'))).toBeTruthy()
  })
})

describe('the language shown is the language sent', () => {
  it('sends Spanish when the page opens in Spanish, and keeps it for a refresh', async () => {
    await i18n.changeLanguage('es')
    show(LINK)
    await signIn()
    await waitFor(() => expect(useSessionStore.getState().token).toBe('child-tok'))
    expect(logins()[0].locale).toBe('es')
    // AppShell restores the screens from this after a refresh.
    expect(useSessionStore.getState().locale).toBe('es')
  })

  it('keeps an English choice on an install whose default is Spanish', async () => {
    await i18n.changeLanguage('es')
    show(LINK)
    fireEvent.click(await screen.findByText('English'))
    await signIn()
    await waitFor(() => expect(useSessionStore.getState().locale).toBe('en'))
    expect(logins()[0].locale).toBe('en')
  })

  it('still matches after signing out of a Spanish session', async () => {
    show(LINK)
    fireEvent.click(await screen.findByText('Español'))
    await signIn()
    await waitFor(() => expect(useSessionStore.getState().token).toBe('child-tok'))
    act(() => useSessionStore.getState().logout())
    cleanup()
    show(LINK)
    await screen.findByText('Estudiante')
    await signIn()
    await waitFor(() => expect(logins()).toHaveLength(2))
    expect(logins()[1].locale).toBe('es')
  })

  it('returns the page to English when the server does not offer the language showing', async () => {
    server['/api/auth/locales'] = () => json(200, { locales: [] })
    await i18n.changeLanguage('es')
    show(LINK)
    await screen.findByText('Student')
    await signIn()
    await waitFor(() => expect(logins()[0]?.locale).toBe('en'))
  })

  it('does not change the language because the question could not be asked', async () => {
    server['/api/auth/locales'] = () => json(503, {})
    await i18n.changeLanguage('es')
    show(LINK)
    await signIn()
    await waitFor(() => expect(logins()[0]?.locale).toBe('es'))
  })
})
