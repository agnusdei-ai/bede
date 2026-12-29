/**
 * Every way the voice step can fail must end with a button to press. It used
 * to stay on "Checking your voice…" or "Listening…" for good.
 */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const recorder = vi.hoisted(() => ({
  options: {} as { onComplete?: (b: Blob) => void; onError?: (r: string) => void },
  startRecording: vi.fn(),
  stopRecording: vi.fn(),
}))
vi.mock('../hooks/useVoiceRecorder', () => ({
  useVoiceRecorder: (options: typeof recorder.options) => {
    recorder.options = options
    return { level: 0, startRecording: recorder.startRecording, stopRecording: recorder.stopRecording }
  },
}))

import i18n from '../i18n'
import VoiceVerification from './VoiceVerification'

const onVerified = vi.fn()
const onBack = vi.fn()
const onParentSignIn = vi.fn()
let reply: (url: string) => Promise<Response>

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status })

function show(passwordClosed = false) {
  render(
    <VoiceVerification studentName="Sample Learner" token="tok" passwordClosed={passwordClosed}
      onVerified={onVerified} onBack={onBack} onParentSignIn={onParentSignIn} />,
  )
}

/** Tap the mic, speak, tap stop: the recorder hands over a recording. */
async function speak() {
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start recording' })) })
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Stop recording' })) })
}

beforeEach(() => {
  vi.clearAllMocks()
  recorder.startRecording.mockResolvedValue(undefined)
  recorder.stopRecording.mockImplementation(async () => {
    const wav = new Blob(['x'], { type: 'audio/wav' })
    recorder.options.onComplete?.(wav)
    return wav
  })
  vi.stubGlobal('fetch', vi.fn((url: string) => reply(url)))
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  void i18n.changeLanguage('en')
})

describe('a voice check the server refuses', () => {
  it('shows the set-up message and the way back on a device no parent has assigned', async () => {
    reply = async () => json(403, { detail: 'Ask your parent or teacher to set up this device.' })
    show()
    await speak()
    expect((await screen.findByRole('alert')).textContent).toContain('Ask your parent or teacher to set up this device.')
    expect(screen.queryByText(/Checking your voice/)).toBeNull()
    // Neither can help until the device is assigned.
    expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull()
    expect(screen.queryByRole('button', { name: /parent/i })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Back to sign-in' }))
    expect(onBack).toHaveBeenCalled()
  })

  it.each([[404, /check your name/], [401, /ran out of time/]])('explains a %i and offers the way back', async (status, text) => {
    reply = async () => json(status, { detail: 'Resource unavailable' })
    show()
    await speak()
    expect((await screen.findByRole('alert')).textContent).toMatch(text)
    expect(screen.getByRole('button', { name: 'Back to sign-in' })).toBeTruthy()
  })

  it.each([415, 500, 503])('offers another try after a %i', async (status) => {
    reply = async () => json(status, { detail: 'internal wording' })
    show()
    await speak()
    await screen.findByText(/could not check your voice just now/)
    expect(screen.getByRole('button', { name: 'Ask a parent to approve' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
    expect(screen.getByRole('button', { name: 'Start recording' })).toBeTruthy()
  })

  it('offers another try when the network drops', async () => {
    reply = async () => { throw new TypeError('Failed to fetch') }
    show()
    await speak()
    expect(await screen.findByRole('button', { name: 'Try again' })).toBeTruthy()
  })

  it('stops waiting when the server never answers', async () => {
    vi.useFakeTimers()
    reply = () => new Promise(() => {})
    show()
    await speak()
    expect(screen.getByText(/Checking your voice/)).toBeTruthy()
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
  })

  it('says it in Spanish on a Spanish screen', async () => {
    await i18n.changeLanguage('es')
    reply = async () => json(403, {})
    show()
    await speak()
    expect((await screen.findByRole('alert')).textContent).toMatch(/configure este dispositivo/)
    expect(screen.getByRole('button', { name: 'Regresar a la entrada' })).toBeTruthy()
  })
})

describe('a recording that never happened', () => {
  it('says a too-short recording was too short', async () => {
    recorder.stopRecording.mockResolvedValue(null)
    show()
    await speak()
    await screen.findByText(/too short to hear/)
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
    expect(fetch).not.toHaveBeenCalled()
  })

  it.each([['permission-denied', /not allowed to use the microphone/], ['unavailable', /could not find a microphone/]])(
    'explains a microphone that is %s', async (reason, text) => {
      recorder.startRecording.mockImplementation(async () => { recorder.options.onError?.(reason) })
      show()
      await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start recording' })) })
      await screen.findByText(text)
      expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
    })

  it('recovers where the browser has no microphone support, and frees the recorder', async () => {
    recorder.startRecording.mockRejectedValue(new TypeError('getUserMedia of undefined'))
    recorder.stopRecording.mockResolvedValue(null)
    show()
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Start recording' })) })
    await screen.findByText(/could not find a microphone/)
    expect(recorder.stopRecording).toHaveBeenCalled()
    expect(screen.getByRole('button', { name: 'Try again' })).toBeTruthy()
  })
})

describe('parent approval', () => {
  const openApproval = () => fireEvent.click(screen.getByText(/Skip voice check/))
  const typePassword = () => {
    fireEvent.change(screen.getByPlaceholderText('Parent password'), { target: { value: 'sample-value' } })
    fireEvent.click(screen.getByText('Approve Session'))
  }

  it('gives directions, not a password box, when there is no parent password', () => {
    show(true)
    openApproval()
    expect(screen.queryByPlaceholderText('Parent password')).toBeNull()
    expect(screen.getByText(/enroll this child's voice, or turn voice verification off/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Sign in as parent' }))
    expect(onParentSignIn).toHaveBeenCalled()
    expect(onVerified).not.toHaveBeenCalled()
  })

  it.each([
    [410, { detail: 'Password sign-in is closed.' }],
    [200, { access_token: 'pending', role: 'parent_pending', mfa_required: true, mfa_methods: ['totp'] }],
  ])('gives the same directions when the server answers the password with %i', async (status, body) => {
    reply = async () => json(status, body)
    show()
    openApproval()
    typePassword()
    await screen.findByText(/turn voice verification off/)
    expect(screen.queryByText(/Incorrect password/)).toBeNull()
    expect(onVerified).not.toHaveBeenCalled()
  })

  it.each([
    [401, 'Invalid credentials', /Incorrect password/],
    [429, 'Too many incorrect attempts', /Too many incorrect attempts/],
    [500, 'internal wording', /could not approve this just now/],
  ])('tells the truth about a %i', async (status, detail, text) => {
    reply = async () => json(status, { detail })
    show()
    openApproval()
    typePassword()
    await screen.findByText(text)
    expect(onVerified).not.toHaveBeenCalled()
  })

  it('still approves with the right password', async () => {
    reply = async (url) => url.includes('/auth/login')
      ? json(200, { access_token: 'parent-tok', role: 'parent' })
      : json(200, { verified: true, score: null, level: 'high', message: 'ok', parent_override: true })
    show()
    openApproval()
    typePassword()
    await waitFor(() => expect(onVerified).toHaveBeenCalled())
  })
})
