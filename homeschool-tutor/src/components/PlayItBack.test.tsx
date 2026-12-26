import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import '../i18n'
import PlayItBack from './PlayItBack'
import * as api from '../services/api'

const recorder = { isRecording: false, startRecording: vi.fn(), stopRecording: vi.fn() }
let options: { onComplete?: (b: Blob) => void; onError?: () => void; rawSound?: boolean } = {}
vi.mock('../hooks/useVoiceRecorder', () => ({
  useVoiceRecorder: (given: typeof options) => { options = given; return recorder },
}))

const played: string[] = []
const melody = { melody_id: 'm1', notes: ['C', 'D', 'E', 'G'], sound: 'MELODY' }

beforeEach(() => {
  played.length = 0
  vi.stubGlobal('Audio', class {
    constructor(private src: string) {}
    play() { played.push(this.src.split(',')[1]); return Promise.resolve() }
    pause() {}
  })
  vi.spyOn(api, 'fetchPlayBackMelody').mockResolvedValue(melody)
})
afterEach(() => { cleanup(); vi.restoreAllMocks(); vi.unstubAllGlobals() })

async function open() {
  const view = render(<PlayItBack token="t" studentName="Ava" onClose={() => {}} />)
  await screen.findByRole('button', { name: /hear the melody/i })
  return view
}
const notes = () => screen.getAllByRole('listitem')
async function answer(result: api.PlayBackResult) {
  vi.spyOn(api, 'sendPlayBackRecording').mockResolvedValue(result)
  await act(async () => { options.onComplete?.(new Blob(['x'])) })
}

describe('Play It Back', () => {
  it('hides the notes, plays the melody on request and records the sound untouched', async () => {
    await open()
    expect(notes().map((n) => n.textContent)).toEqual(['♪', '♪', '♪', '♪'])
    expect(options.rawSound).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: /hear the melody/i }))
    expect(played).toEqual(['MELODY'])
    fireEvent.click(screen.getByRole('button', { name: /show me the notes/i }))
    expect(notes().map((n) => n.textContent)).toEqual(['C', 'D', 'E', 'G'])
  })

  it('lights every note and plays the fanfare when the melody is right', async () => {
    await open()
    await answer({ heard: true, right: true, matched: 4, cheer: 'CHEER' })
    expect(notes().every((n) => n.hasAttribute('data-lit'))).toBe(true)
    expect(screen.getByText('You played it!')).toBeTruthy()
    expect(played).toEqual(['CHEER'])
  })

  it('lights only the notes that were matched and names the next one, with no fanfare', async () => {
    await open()
    await answer({ heard: true, right: false, matched: 2, next_note: 'E' })
    expect(notes().map((n) => n.hasAttribute('data-lit'))).toEqual([true, true, false, false])
    expect(screen.getByText(/The first 2 notes are yours! Next comes E\./)).toBeTruthy()
    expect(played).toEqual([])
    expect(document.body.textContent).not.toMatch(/wrong|score|streak/i)
  })

  it('says when nothing was heard, and when the microphone cannot be used', async () => {
    await open()
    await answer({ heard: false, right: false, matched: 0 })
    expect(screen.getByText(/didn’t hear a note/i)).toBeTruthy()
    act(() => options.onError?.())
    expect(screen.getByRole('alert').textContent).toMatch(/microphone/i)
  })

  it('stops the microphone when the screen is closed', async () => {
    const view = await open()
    recorder.stopRecording.mockClear()
    view.unmount()
    expect(recorder.stopRecording).toHaveBeenCalled()
  })
})
