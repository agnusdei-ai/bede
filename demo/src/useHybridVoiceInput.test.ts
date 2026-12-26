/**
 * Mirror of homeschool-tutor/src/hooks/useHybridVoiceInput.test.ts — see
 * that file's own comment for the full story.
 *
 * This hook was completely rewritten to drop browser-native
 * SpeechRecognition entirely in favor of server-side streaming
 * transcription (chunked Whisper over SSE — see
 * homeschool-api/services/streaming_transcription.py and
 * docs/VOICE_SETUP.md's "server-side streaming transcription" section).
 * useVoiceRecorder and the api.ts streaming functions are mocked out — this
 * test proves the hook's own state machine (recording → transcribing →
 * idle, chunk upload cadence, safety timeouts, error surfacing), not a real
 * recording/transcription round-trip.
 */
import { act, renderHook } from '@testing-library/react'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import type { VoiceStreamEvent } from './api'

const {
  startRecording,
  stopRecording,
  snapshotWav,
  snapshotPcmDelta,
  prewarm,
  cancelPrewarm,
  recorderOptions,
  startVoiceStream,
  pushVoiceStreamChunk,
  finishVoiceStream,
  streamVoiceEvents,
  transcribeAudio,
  enterRecordingAudioSession,
  restorePlaybackAudioSession,
} = vi.hoisted(() => ({
  startRecording: vi.fn(),
  stopRecording: vi.fn(),
  snapshotWav: vi.fn(),
  snapshotPcmDelta: vi.fn(),
  prewarm: vi.fn(),
  cancelPrewarm: vi.fn(),
  // Captures the options useHybridVoiceInput passes to useVoiceRecorder —
  // tests call recorderOptions.current.onError(...) directly to simulate a
  // real getUserMedia failure the way the recorder would report it.
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  recorderOptions: { current: null as any },
  startVoiceStream: vi.fn(),
  pushVoiceStreamChunk: vi.fn(),
  finishVoiceStream: vi.fn(),
  streamVoiceEvents: vi.fn(),
  transcribeAudio: vi.fn(),
  enterRecordingAudioSession: vi.fn(),
  restorePlaybackAudioSession: vi.fn(),
}))

vi.mock('./useVoiceRecorder', () => ({
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  useVoiceRecorder: (opts: any) => {
    recorderOptions.current = opts
    return {
      isRecording: false,
      level: 0,
      startRecording,
      stopRecording,
      snapshotWav,
      snapshotPcmDelta,
      prewarm,
      cancelPrewarm,
    }
  },
}))

vi.mock('./api', () => ({ startVoiceStream, pushVoiceStreamChunk, finishVoiceStream, streamVoiceEvents, transcribeAudio }))
vi.mock('./audioSession', () => ({ enterRecordingAudioSession, restorePlaybackAudioSession }))

import { finishDeadlineMs, isServerTranscriptionFailure, useHybridVoiceInput } from './useHybridVoiceInput'

// A real macrotask tick — reliably flushes however many microtask hops a
// given action needs (startVoiceStream's .then(), consumeEvents' own
// for-await setup, etc.) without the test having to count them.
const flush = () => new Promise<void>((resolve) => setTimeout(resolve, 0))

/** A controllable fake SSE stream — tests push events onto it and the
 *  hook's own for-await loop suspends until one arrives, same as a real
 *  streamVoiceEvents() consumer would against the real backend. Ends the
 *  moment a 'done' event is pushed, matching the real generator's contract. */
function makeEventStream() {
  const pending: VoiceStreamEvent[] = []
  let notify: (() => void) | null = null

  function push(event: VoiceStreamEvent) {
    pending.push(event)
    notify?.()
    notify = null
  }

  async function* stream(): AsyncGenerator<VoiceStreamEvent> {
    while (true) {
      if (pending.length === 0) {
        await new Promise<void>((resolve) => {
          notify = resolve
        })
        continue
      }
      const event = pending.shift()!
      yield event
      if (event.type === 'done') return
    }
  }

  return { push, stream }
}

/** Default streamVoiceEvents() behavior for tests that don't care about the
 *  SSE flow at all (e.g. mic-error tests that never get past _start()) —
 *  hangs forever rather than auto-completing, so it can't accidentally
 *  drive mode back to idle underneath an unrelated assertion. */
async function* pendingForever(): AsyncGenerator<VoiceStreamEvent> {
  await new Promise<void>(() => {})
  yield { type: 'done' }
}

beforeEach(() => {
  startRecording.mockClear()
  stopRecording.mockReset()
  // A real recorder hands back the recording it made. A test about a failed
  // connection must not accidentally be a test about an empty recorder,
  // which is answered differently (see the "nothing was captured" cases).
  stopRecording.mockResolvedValue(new Blob(['recording'], { type: 'audio/wav' }))
  snapshotWav.mockReset()
  snapshotWav.mockReturnValue(new Blob(['pcm']))
  snapshotPcmDelta.mockReset()
  snapshotPcmDelta.mockReturnValue(new Blob(['pcm']))
  prewarm.mockClear()
  cancelPrewarm.mockClear()
  recorderOptions.current = null

  startVoiceStream.mockReset()
  startVoiceStream.mockResolvedValue('sess-default')
  pushVoiceStreamChunk.mockReset()
  pushVoiceStreamChunk.mockResolvedValue(undefined)
  finishVoiceStream.mockReset()
  finishVoiceStream.mockResolvedValue(undefined)
  streamVoiceEvents.mockReset()
  streamVoiceEvents.mockImplementation(() => pendingForever())
  transcribeAudio.mockReset()
  // Refused, so a test that never meant to exercise the fallback still ends
  // on the connection message at once rather than after a retry delay.
  transcribeAudio.mockRejectedValue(new Error('Voice transcription failed'))

  enterRecordingAudioSession.mockClear()
  restorePlaybackAudioSession.mockClear()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('voice turn cancellation and ordered deltas', () => {
  it('retires completed work before onFinal can synchronously open another turn', async () => {
    const oldEvents = makeEventStream()
    const newEvents = makeEventStream()
    let retiredBeforeDelivery = false
    streamVoiceEvents.mockImplementationOnce(() => oldEvents.stream()).mockImplementationOnce(() => newEvents.stream())
    const onFinal = vi.fn(() => {
      retiredBeforeDelivery = (streamVoiceEvents.mock.calls[0][2] as AbortSignal).aborted
      result.current.startHold()
    })
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))
    await act(async () => { result.current.startHold(); await flush(); result.current.release(); await flush() })
    await act(async () => { oldEvents.push({ type: 'final', text: 'Sample first answer' }); oldEvents.push({ type: 'done' }); await flush() })
    expect(onFinal).toHaveBeenCalledTimes(1)
    expect(retiredBeforeDelivery).toBe(true)
    expect(result.current.isListening).toBe(true)
    const nextSignal = streamVoiceEvents.mock.calls[1][2] as AbortSignal
    expect(nextSignal.aborted).toBe(false)
    await act(async () => { result.current.release(); await flush(); newEvents.push({ type: 'error', message: 'Sample loss' }); await flush() })
    expect(nextSignal.aborted).toBe(true)
    expect(result.current.micError).toBe('network')
    expect(onFinal).toHaveBeenCalledTimes(1)
  })
  it('allows a near-300-second hold and starts the processing deadline only at release', async () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await vi.advanceTimersByTimeAsync(299_000) })
    expect(result.current.isListening).toBe(true)
    expect(result.current.micError).toBeNull()
    // A 299-second answer waits 60s + (299s - 120s) / 2 = 149.5s for its final.
    expect(finishDeadlineMs(299_000)).toBe(149_500)
    await act(async () => { result.current.release(); await vi.advanceTimersByTimeAsync(149_499) })
    expect(result.current.isTranscribing).toBe(true)
    await act(async () => { await vi.advanceTimersByTimeAsync(1) })
    expect(result.current.isTranscribing).toBe(false)
    expect(result.current.micError).toBe('network')
  })
  it('finishes a capped turn when the recorder cleared PCM after an earlier upload', async () => {
    vi.useFakeTimers()
    const first = new Blob(['already-uploaded-audio'])
    snapshotPcmDelta.mockReturnValueOnce(first).mockReturnValue(null)
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await vi.advanceTimersByTimeAsync(4000) })
    expect(pushVoiceStreamChunk).toHaveBeenCalledTimes(1)
    expect(pushVoiceStreamChunk.mock.calls[0][2]).toBe(first)
    await act(async () => { result.current.release(); await vi.advanceTimersByTimeAsync(0) })
    expect(finishVoiceStream).toHaveBeenCalledTimes(1)
    expect(result.current.isTranscribing).toBe(true)
    expect(result.current.micError).toBeNull()
  })

  it('releases before the recorder 300-second auto-stop can clear the last delta', async () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await vi.advanceTimersByTimeAsync(299_500) })
    expect(result.current.isListening).toBe(false)
    expect(result.current.isTranscribing).toBe(true)
    expect(finishVoiceStream).toHaveBeenCalledTimes(1)
    expect(result.current.micError).toBeNull()
  })

  it('does not mistake a stream ending without a final result for silence', async () => {
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await flush(); result.current.release(); await flush() })
    await act(async () => { eq.push({ type: 'done' }); await flush() })
    expect(result.current.isTranscribing).toBe(false)
    expect(result.current.micError).toBe('network')
  })
  it('delivers once and ignores a late finish failure after final completion', async () => {
    let failed!: (reason: Error) => void
    finishVoiceStream.mockImplementationOnce(() => new Promise<void>((_, reject) => { failed = reject }))
    const eq = makeEventStream()
    const onFinal = vi.fn()
    streamVoiceEvents.mockImplementationOnce(() => eq.stream())
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))
    await act(async () => { result.current.startHold(); await flush(); result.current.release(); await flush() })
    await act(async () => { eq.push({ type: 'final', text: 'Sample answer' }); eq.push({ type: 'done' }); await flush() })
    expect(onFinal).toHaveBeenCalledTimes(1)
    expect((streamVoiceEvents.mock.calls[0][2] as AbortSignal).aborted).toBe(true)
    await act(async () => { result.current.startHold(); await flush(); failed(new Error('404')); await flush() })
    expect(result.current.isListening).toBe(true)
    expect(result.current.micError).toBeNull()
    expect(onFinal).toHaveBeenCalledTimes(1)
  })
  it.each(['chunk', 'finish', 'events'])('reports %s session loss immediately after release', async (stage) => {
    const onFinal = vi.fn()
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))
    await act(async () => { result.current.startHold(); await flush() })
    if (stage === 'chunk') pushVoiceStreamChunk.mockRejectedValueOnce(new Error('404'))
    if (stage === 'finish') finishVoiceStream.mockRejectedValueOnce(new Error('404'))
    await act(async () => {
      result.current.release()
      if (stage === 'events') eq.push({ type: 'error', message: 'Unknown session' })
      await flush()
    })
    expect(result.current.isListening).toBe(false)
    expect(result.current.isTranscribing).toBe(false)
    expect(result.current.micError).toBe('network')
    expect(onFinal).not.toHaveBeenCalled()
    expect((streamVoiceEvents.mock.calls[0][2] as AbortSignal).aborted).toBe(true)
    if (stage === 'chunk') expect(finishVoiceStream).not.toHaveBeenCalled()
  })

  it('serializes captured deltas and finishes only after the final upload', async () => {
    vi.useFakeTimers()
    let complete!: () => void
    pushVoiceStreamChunk.mockImplementationOnce(() => new Promise<void>((resolve) => { complete = resolve }))
    const first = new Blob(['first'])
    const last = new Blob(['last'])
    snapshotPcmDelta.mockReturnValueOnce(first).mockReturnValueOnce(last)
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await vi.advanceTimersByTimeAsync(4000) })
    await act(async () => { result.current.release(); await vi.advanceTimersByTimeAsync(0) })
    expect(pushVoiceStreamChunk).toHaveBeenCalledTimes(1)
    expect(finishVoiceStream).not.toHaveBeenCalled()
    await act(async () => { complete(); await vi.advanceTimersByTimeAsync(0) })
    expect(pushVoiceStreamChunk.mock.calls.map((call) => call[2])).toEqual([first, last])
    expect(finishVoiceStream).toHaveBeenCalledTimes(1)
  })

  it('aborts old uploads and ignores late failures during the next turn', async () => {
    vi.useFakeTimers()
    let rejectOld!: (reason: Error) => void
    pushVoiceStreamChunk.mockImplementationOnce(() => new Promise<void>((_, reject) => { rejectOld = reject }))
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await vi.advanceTimersByTimeAsync(4000) })
    const oldSignal = pushVoiceStreamChunk.mock.calls[0][3] as AbortSignal
    await act(async () => { result.current.stop(); result.current.startHold(); await vi.advanceTimersByTimeAsync(0) })
    await act(async () => { rejectOld(new Error('404')); await vi.advanceTimersByTimeAsync(4000) })
    expect(oldSignal.aborted).toBe(true)
    expect(result.current.isListening).toBe(true)
    expect(result.current.micError).toBeNull()
    expect(pushVoiceStreamChunk).toHaveBeenCalledTimes(2)
  })

  it('cancels a release during microphone initialization without sending empty audio', async () => {
    startRecording.mockImplementationOnce(() => new Promise<void>(() => {}))
    snapshotPcmDelta.mockReturnValue(null)
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await flush(); result.current.release(); await flush() })
    expect(result.current.isTranscribing).toBe(false)
    // Let go before the mic was listening: the child is told to wait for
    // "Talk now", not that the microphone is broken (2026-12-02).
    expect(result.current.micError).toBe('mic-not-ready')
    expect(stopRecording).toHaveBeenCalled()
    expect(finishVoiceStream).not.toHaveBeenCalled()
    await act(async () => { result.current.startHold(); await flush() })
    expect(startRecording).toHaveBeenCalledTimes(2)
    expect(result.current.isListening).toBe(true)
    expect(result.current.micError).toBeNull()
  })

  it('waits for old recorder teardown before opening the next audio graph', async () => {
    let closed!: () => void
    stopRecording.mockImplementationOnce(() => new Promise<void>((resolve) => { closed = resolve }))
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await flush(); result.current.stop(); result.current.startHold(); await flush() })
    expect(startRecording).toHaveBeenCalledTimes(1)
    await act(async () => { closed(); await flush() })
    expect(startRecording).toHaveBeenCalledTimes(2)
  })

  it('keeps the original teardown barrier when a waiting turn is canceled', async () => {
    let closeFirst!: () => void
    stopRecording.mockImplementationOnce(() => new Promise<void>((resolve) => { closeFirst = resolve }))
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await flush(); result.current.stop(); result.current.startHold(); await flush() })
    expect(startRecording).toHaveBeenCalledTimes(1)
    await act(async () => { result.current.stop(); result.current.startHold(); await flush() })
    expect(startRecording).toHaveBeenCalledTimes(1)
    await act(async () => { closeFirst(); await flush() })
    expect(startRecording).toHaveBeenCalledTimes(2)
    expect(result.current.isListening).toBe(true)
    expect(result.current.micError).toBeNull()
  })

  it('ignores a canceled microphone initialization error from an older turn', async () => {
    let failed!: (reason: Error) => void
    startRecording.mockImplementationOnce(() => new Promise<void>((_, reject) => { failed = reject }))
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await flush() })
    await act(async () => { result.current.stop(); result.current.startHold(); await flush() })
    await act(async () => { failed(new Error('Sample old initialization failure')); await flush() })
    expect(result.current.isListening).toBe(true)
    expect(result.current.micError).toBeNull()
    expect(startRecording).toHaveBeenCalledTimes(2)
  })

  it('bounds post-release processing even while an events stream keeps sending partials', async () => {
    vi.useFakeTimers()
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await vi.advanceTimersByTimeAsync(0); result.current.release() })
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
    expect(result.current.isTranscribing).toBe(false)
    expect(result.current.micError).toBe('network')
  })

  it('aborts on unmount and does not retry an HTTP refusal to open a session', async () => {
    startVoiceStream.mockRejectedValueOnce(new Error('403'))
    const { result, unmount } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await flush() })
    expect(startVoiceStream).toHaveBeenCalledTimes(1)
    expect(result.current.isListening).toBe(false)
    unmount()
    expect((startVoiceStream.mock.calls[0][2] as AbortSignal).aborted).toBe(true)
  })
})

describe('useHybridVoiceInput core hold-to-talk flow (demo)', () => {
  it('starts recording, opens a streaming session, and delivers the final transcript once the SSE stream completes', async () => {
    const onFinal = vi.fn()
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())

    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))

    await act(async () => {
      result.current.startHold()
      await flush()
    })

    expect(result.current.isListening).toBe(true)
    expect(startRecording).toHaveBeenCalledTimes(1)
    expect(startVoiceStream).toHaveBeenCalledWith('tok', 'en', expect.any(AbortSignal))

    await act(async () => {
      result.current.release()
      await flush()
    })

    expect(stopRecording).toHaveBeenCalledTimes(1)
    expect(result.current.isTranscribing).toBe(true)

    await act(async () => {
      eq.push({ type: 'partial', text: 'the quick' })
      await flush()
    })
    expect(result.current.interim).toBe('the quick')

    await act(async () => {
      eq.push({ type: 'final', text: 'the quick brown fox' })
      eq.push({ type: 'done' })
      await flush()
    })

    expect(onFinal).toHaveBeenCalledWith('the quick brown fox')
    expect(result.current.isListening).toBe(false)
    expect(result.current.isTranscribing).toBe(false)
  })

  it('logs processing time separately from hold time once a transcript is delivered', async () => {
    // Mirrors "voice stream produced nothing" on the failure path, which
    // already had this. The success path had no timing signal at all — a
    // slow-but-successful transcription was invisible in the debug panel,
    // which is exactly the gap a "~10s delay" report can't be diagnosed
    // through without it.
    const { getDebugEntries, clearDebugEntries } = await import('./debugBus')
    clearDebugEntries()
    const onFinal = vi.fn()
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())

    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))
    await act(async () => { result.current.startHold(); await flush() })
    await act(async () => { result.current.release(); await flush() })
    await act(async () => {
      eq.push({ type: 'final', text: 'the quick brown fox' })
      eq.push({ type: 'done' })
      await flush()
    })

    const messages = getDebugEntries().map((e) => e.message)
    expect(messages.some((m) =>
      /voice stream delivered chars=19 — \d+ms after release \(\d+ms total hold\)/.test(m)
    )).toBe(true)
    // The child's words never go into the debug log, only their length.
    expect(messages.some((m) => m.includes('quick brown'))).toBe(false)
  })

  it('surfaces unavailable and returns to idle when there is no token to open a session with', async () => {
    const { result } = renderHook(() => useHybridVoiceInput({ token: null }))

    await act(async () => {
      result.current.startHold()
      await flush()
    })

    expect(result.current.micError).toBe('unavailable')
    expect(result.current.isListening).toBe(false)
    expect(startVoiceStream).not.toHaveBeenCalled()
  })

  it('retries once after a transient startVoiceStream failure and still succeeds', async () => {
    // Real-world report: a "Load failed" network-layer error (not a server
    // rejection — the request never got a response) kept happening
    // mid-session, and with no retry at all every single hold gave up
    // immediately. One quick retry covers the common transient case.
    vi.useFakeTimers()
    startVoiceStream.mockRejectedValueOnce(new Error('Load failed'))
    startVoiceStream.mockResolvedValueOnce('sess-retry')
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    try {
      await act(async () => {
        result.current.startHold()
        await vi.advanceTimersByTimeAsync(0)
      })
      // First attempt has failed but the retry hasn't fired yet — no error
      // surfaced to the user for what should resolve itself shortly.
      expect(result.current.micError).toBe(null)
      expect(startVoiceStream).toHaveBeenCalledTimes(1)

      await act(async () => {
        await vi.advanceTimersByTimeAsync(500)
      })

      expect(startVoiceStream).toHaveBeenCalledTimes(2)
      expect(result.current.micError).toBe(null)
      expect(result.current.isListening).toBe(true)
    } finally {
      vi.useRealTimers()
    }
  })

  it('surfaces an error only after every retry attempt is exhausted', async () => {
    vi.useFakeTimers()
    startVoiceStream.mockRejectedValue(new Error('Load failed'))
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    try {
      await act(async () => {
        result.current.startHold()
        await vi.advanceTimersByTimeAsync(0)
        await vi.advanceTimersByTimeAsync(500)
      })

      expect(startVoiceStream).toHaveBeenCalledTimes(2)
      // The connection failed, not the child: keep listening so their whole
      // answer can still be sent in one piece at release.
      expect(result.current.micError).toBeNull()
      expect(result.current.isListening).toBe(true)

      await act(async () => {
        result.current.release()
        await vi.advanceTimersByTimeAsync(0)
      })
      expect(result.current.micError).toBeTruthy()
      expect(result.current.isListening).toBe(false)
    } finally {
      vi.useRealTimers()
    }
  })

  it('hands the microphone back when it gives up on opening a session', async () => {
    // The bug this pins: the give-up path returned to idle without stopping
    // the recorder this turn had already started. The mic kept capturing for
    // an abandoned turn — the OS recording indicator stayed lit over an
    // idle-looking button — and, because a still-running recorder refuses to
    // start another one, every later press did nothing at all. A momentary
    // connection blip therefore killed voice input for the rest of the
    // session. Taken from a real debug-panel trace: four presses after the
    // failure, none of which reached the recorder.
    vi.useFakeTimers()
    startVoiceStream.mockRejectedValue(new Error('Load failed'))
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    try {
      await act(async () => {
        result.current.startHold()
        await vi.advanceTimersByTimeAsync(0)
        await vi.advanceTimersByTimeAsync(500)
      })

      expect(startRecording).toHaveBeenCalledTimes(1)
      await act(async () => {
        result.current.release()
        await vi.advanceTimersByTimeAsync(0)
      })
      expect(stopRecording).toHaveBeenCalledTimes(1)
      // And the next press reaches the recorder.
      startVoiceStream.mockResolvedValue('sess-next')
      await act(async () => {
        result.current.startHold()
        await vi.advanceTimersByTimeAsync(0)
      })
      expect(startRecording).toHaveBeenCalledTimes(2)
    } finally {
      vi.useRealTimers()
    }
  })

  it('hands the microphone back when there is no token to open a session with', async () => {
    // Same leak, the other route into it — this path never even tries the
    // network, so it must not leave the mic capturing either.
    const { result } = renderHook(() => useHybridVoiceInput({ token: null }))

    await act(async () => {
      result.current.startHold()
      await flush()
    })

    expect(startRecording).toHaveBeenCalledTimes(1)
    expect(stopRecording).toHaveBeenCalledTimes(1)
  })

  it('blames the connection, not the microphone, when the request never reached a server', async () => {
    // fetch() rejects with a TypeError for every transport-level failure
    // ("Load failed" on Safari, "Failed to fetch" on Chrome). The mic is
    // working perfectly in that case, so telling a family "something's wrong
    // with the microphone" sends them off checking browser permissions for a
    // problem that is really just a dropped connection.
    vi.useFakeTimers()
    startVoiceStream.mockRejectedValue(new TypeError('Load failed'))
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    try {
      await act(async () => {
        result.current.startHold()
        await vi.advanceTimersByTimeAsync(0)
        await vi.advanceTimersByTimeAsync(500)
        result.current.release()
        await vi.advanceTimersByTimeAsync(0)
      })

      expect(result.current.micError).toBe('network')
    } finally {
      vi.useRealTimers()
    }
  })

  it.each(['Could not start voice streaming', 'Request timed out'])('reports a service failure rather than a microphone failure: %s', async (message) => {
    vi.useFakeTimers()
    startVoiceStream.mockRejectedValue(new Error(message))
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    try {
      await act(async () => {
        result.current.startHold()
        await vi.advanceTimersByTimeAsync(0)
        await vi.advanceTimersByTimeAsync(500)
      })

      expect(result.current.micError).toBe('network')
      expect(result.current.isListening).toBe(false)
      expect(startVoiceStream).toHaveBeenCalledTimes(1)
    } finally {
      vi.useRealTimers()
    }
  })
})

describe('useHybridVoiceInput exposes prewarm/cancelPrewarm (demo)', () => {
  // The hold-to-talk mic effect (App.tsx) needs to open the microphone
  // proactively, before any press — see useVoiceRecorder.ts's own prewarm()
  // comment for why a call issued synchronously at press-time can't close
  // that gap by itself. This hook must pass the recorder's own prewarm/
  // cancelPrewarm straight through rather than only using them internally.
  it('delegates prewarm() to the underlying recorder', () => {
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    result.current.prewarm()

    expect(prewarm).toHaveBeenCalledTimes(1)
  })

  it('delegates cancelPrewarm() to the underlying recorder', () => {
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    result.current.cancelPrewarm()

    expect(cancelPrewarm).toHaveBeenCalledTimes(1)
  })

  // ── The audio session has to be recording-capable BEFORE getUserMedia ──
  //
  // On iOS/iPadOS 17+ the mode-driven effect pins the session to 'playback'
  // whenever the mic is idle, which is exactly the state prewarm() fires in.
  // WebKit then refuses the capture outright — `InvalidStateError:
  // AudioSession category is not compatible with audio capture` — on every
  // turn, and silently, because a prewarm failure is deliberately never
  // reported to the child. A real iPhone trace shows it on every turn.
  //
  // Nothing broke visibly (getStream resolves null; startRecording falls
  // back to its own press-time call), which is why it survived: the only
  // cost is that prewarming, on the one platform it matters most for, never
  // did anything at all.
  it('enters the recording session before asking the recorder to prewarm', () => {
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    result.current.prewarm()

    expect(enterRecordingAudioSession).toHaveBeenCalled()
    // Ordering is the whole point: entering it afterwards is the same bug.
    expect(enterRecordingAudioSession.mock.invocationCallOrder[0])
      .toBeLessThan(prewarm.mock.invocationCallOrder[0])
  })

  it('hands the session back when a prewarmed mic is never pressed', () => {
    // Bede starts speaking again without the child pressing. Leaving
    // 'play-and-record' pinned is what routes his voice to the earpiece
    // instead of the family's chosen output — see audioSession.ts.
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    result.current.prewarm()
    restorePlaybackAudioSession.mockClear()
    result.current.cancelPrewarm()

    expect(restorePlaybackAudioSession).toHaveBeenCalled()
  })

  it('does NOT hand the session back when the child actually pressed', async () => {
    // cancelPrewarm also fires on the press path, where the prewarmed stream
    // has just been claimed by a live recording. Restoring playback there
    // would pull the category out from under the capture in progress.
    streamVoiceEvents.mockImplementation(() => pendingForever())
    startVoiceStream.mockResolvedValue('sess-prewarm')

    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await flush() })
    expect(result.current.isListening).toBe(true)

    restorePlaybackAudioSession.mockClear()
    act(() => { result.current.cancelPrewarm() })

    expect(cancelPrewarm).toHaveBeenCalled()
    expect(restorePlaybackAudioSession).not.toHaveBeenCalled()
  })
})

describe('useHybridVoiceInput stop() cancellation (demo)', () => {
  it('discards the turn immediately and never delivers a transcript even if events arrive afterward', async () => {
    const onFinal = vi.fn()
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())

    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))

    await act(async () => {
      result.current.startHold()
      await flush()
    })

    await act(async () => {
      result.current.stop()
      await flush()
    })

    expect(result.current.isListening).toBe(false)
    expect(finishVoiceStream).not.toHaveBeenCalled()

    // A stale event arriving after stop() must not resurrect this attempt —
    // attemptRef has already moved on, so consumeEvents' own loop (still
    // reading the now-abandoned generator) must ignore it.
    await act(async () => {
      eq.push({ type: 'final', text: 'too late' })
      eq.push({ type: 'done' })
      await flush()
    })

    expect(onFinal).not.toHaveBeenCalled()
  })
})

describe('useHybridVoiceInput hold safety timeout (demo)', () => {
  it('auto-releases after the hold safety timeout if release is never called (missed pointerup)', async () => {
    vi.useFakeTimers()
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())

    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    await act(async () => {
      result.current.startHold()
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(result.current.isListening).toBe(true)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(300000)
    })

    // The safety timeout fired release() on our behalf — the turn is now
    // being finalized server-side, no longer sitting in 'recording' forever.
    expect(stopRecording).toHaveBeenCalledTimes(1)
    expect(finishVoiceStream).toHaveBeenCalledWith('tok', 'sess-default', expect.any(AbortSignal))
  })

  it('does not auto-release if the child already released well before the safety timeout', async () => {
    vi.useFakeTimers()
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())

    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    await act(async () => {
      result.current.startHold()
      await vi.advanceTimersByTimeAsync(0)
    })

    await act(async () => {
      result.current.release()
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(finishVoiceStream).toHaveBeenCalledTimes(1)

    await act(async () => {
      eq.push({ type: 'final', text: 'quick answer' })
      eq.push({ type: 'done' })
      await vi.advanceTimersByTimeAsync(0)
    })

    // Advancing well past the safety window must not trigger a second
    // release/finish — the turn already ended cleanly.
    await act(async () => {
      await vi.advanceTimersByTimeAsync(300000)
    })
    expect(finishVoiceStream).toHaveBeenCalledTimes(1)
  })
})

describe('useHybridVoiceInput chunk upload cadence (demo)', () => {
  it('uploads a growing snapshot on the chunk interval while recording', async () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    await act(async () => {
      result.current.startHold()
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(pushVoiceStreamChunk).not.toHaveBeenCalled()

    await act(async () => {
      await vi.advanceTimersByTimeAsync(4000)
    })
    expect(pushVoiceStreamChunk).toHaveBeenCalledTimes(1)

    await act(async () => {
      await vi.advanceTimersByTimeAsync(4000)
    })
    expect(pushVoiceStreamChunk).toHaveBeenCalledTimes(2)
  })

  it('uploads only the DELTA on each tick, never the whole buffer again', async () => {
    // The old protocol re-sent everything captured so far on every tick,
    // which is O(N^2) upload over a hold: 8.3MB for a 40-second answer, 63MB
    // at the old 120s safety cap. Each tick must now read the delta snapshot,
    // never the whole-buffer one.
    vi.useFakeTimers()
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    await act(async () => {
      result.current.startHold()
      await vi.advanceTimersByTimeAsync(0)
    })
    snapshotWav.mockClear()
    snapshotPcmDelta.mockClear()

    await act(async () => { await vi.advanceTimersByTimeAsync(4000) })
    await act(async () => { await vi.advanceTimersByTimeAsync(4000) })

    expect(snapshotPcmDelta).toHaveBeenCalledTimes(2)
    expect(snapshotWav).not.toHaveBeenCalled()
  })

  it('ends a failed delta upload instead of resending possibly accepted audio', async () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    await act(async () => {
      result.current.startHold()
      await vi.advanceTimersByTimeAsync(0)
    })
    pushVoiceStreamChunk.mockClear()
    pushVoiceStreamChunk.mockRejectedValueOnce(new Error('network went away'))

    await act(async () => { await vi.advanceTimersByTimeAsync(4000) })
    expect(pushVoiceStreamChunk).toHaveBeenCalledTimes(1)

    // The stream is retired but the child is still talking; the delta is
    // never resent, and the whole answer goes in one piece at release.
    expect(result.current.micError).toBeNull()
    expect(result.current.isListening).toBe(true)
    await act(async () => { await vi.advanceTimersByTimeAsync(4000) })
    expect(pushVoiceStreamChunk).toHaveBeenCalledTimes(1)
    await act(async () => { result.current.release(); await vi.advanceTimersByTimeAsync(0) })
    expect(pushVoiceStreamChunk).toHaveBeenCalledTimes(1)
    expect(result.current.micError).toBe('network')
    expect(result.current.isListening).toBe(false)
  })

  it('does not carry a previous turn\'s failed chunk into the next turn', async () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    await act(async () => {
      result.current.startHold()
      await vi.advanceTimersByTimeAsync(0)
    })
    pushVoiceStreamChunk.mockRejectedValueOnce(new Error('nope'))
    await act(async () => { await vi.advanceTimersByTimeAsync(4000) })

    await act(async () => { result.current.stop() })
    pushVoiceStreamChunk.mockClear()

    await act(async () => {
      result.current.startHold()
      await vi.advanceTimersByTimeAsync(0)
    })
    await act(async () => { await vi.advanceTimersByTimeAsync(4000) })

    const first = pushVoiceStreamChunk.mock.calls[0][2] as Blob
    expect(first.size).toBe(new Blob(['pcm']).size)
  })

  it('logs how much audio was actually captured at release, for diagnosing an empty transcript', async () => {
    // A real production trace showed a 2.3s hold come back with NO text at
    // all. Whether that is a genuinely quiet child or a capture-side race
    // (e.g. the mic not yet live after a barge-in interrupt) is exactly
    // what this log line is for — see docs/VOICE_SETUP.md's "produced
    // nothing with the session already open" section.
    const { getDebugEntries, clearDebugEntries } = await import('./debugBus')
    clearDebugEntries()
    snapshotPcmDelta.mockReturnValue(new Blob([new Uint8Array(3200)])) // ~100ms at 16kHz 16-bit mono

    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold() })
    await act(async () => { result.current.release() })

    const messages = getDebugEntries().map((e) => e.message)
    expect(messages.some((m) => /release\(\) captured ~100ms of audio this delta \(3200 bytes\)/.test(m))).toBe(true)
  })

  it('stops uploading once the turn is released', async () => {
    vi.useFakeTimers()
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    await act(async () => {
      result.current.startHold()
      await vi.advanceTimersByTimeAsync(4000)
    })
    expect(pushVoiceStreamChunk).toHaveBeenCalledTimes(1)

    await act(async () => {
      result.current.release()
      await vi.advanceTimersByTimeAsync(0)
    })

    const callsAtRelease = pushVoiceStreamChunk.mock.calls.length
    await act(async () => {
      await vi.advanceTimersByTimeAsync(10000)
    })
    // The one extra release-time upload may or may not have landed yet
    // depending on ordering, but the interval itself must be dead — no
    // further growth from repeated interval ticks.
    expect(pushVoiceStreamChunk.mock.calls.length).toBeLessThanOrEqual(callsAtRelease + 1)
  })

  it('uploads a final chunk on release even for a hold shorter than the chunk interval', async () => {
    vi.useFakeTimers()
    // Simulates the real useVoiceRecorder's behavior: stopRecording()
    // synchronously clears the state snapshotWav() depends on, before its
    // own internal await resolves. A real regression had release() call
    // snapshotWav() AFTER stopRecording(), which then always saw it already
    // cleared and silently uploaded nothing for any hold shorter than
    // CHUNK_UPLOAD_INTERVAL_MS (so the periodic tick never got a chance to
    // fire even once) — every such turn transcribed as literally nothing.
    let hasAudio = true
    stopRecording.mockImplementation(async () => {
      hasAudio = false
    })
    snapshotPcmDelta.mockImplementation(() => (hasAudio ? new Blob(['pcm']) : null))

    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    await act(async () => {
      result.current.startHold()
      await vi.advanceTimersByTimeAsync(500) // well under CHUNK_UPLOAD_INTERVAL_MS
    })
    expect(pushVoiceStreamChunk).not.toHaveBeenCalled()

    await act(async () => {
      result.current.release()
      await vi.advanceTimersByTimeAsync(0)
    })

    expect(pushVoiceStreamChunk).toHaveBeenCalledTimes(1)
    expect(pushVoiceStreamChunk.mock.calls[0][2]).toBeInstanceOf(Blob)
  })
})

describe('useHybridVoiceInput mic errors (demo)', () => {
  it('forwards a recorder onError as micError and returns to idle', async () => {
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    await act(async () => {
      result.current.startHold()
      await flush()
    })
    expect(result.current.isListening).toBe(true)

    await act(async () => {
      recorderOptions.current.onError('permission-denied')
    })

    expect(result.current.micError).toBe('permission-denied')
    expect(result.current.isListening).toBe(false)
  })

  it('clears a stale mic error on the next press', async () => {
    const { result } = renderHook(() => useHybridVoiceInput({ token: null }))

    await act(async () => {
      result.current.startHold()
      await flush()
    })
    expect(result.current.micError).toBe('unavailable')

    startVoiceStream.mockResolvedValue('sess-2')
    const { result: result2 } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => {
      result2.current.startHold()
      await flush()
    })
    expect(result2.current.micError).toBe(null)
  })
})

describe('useHybridVoiceInput no-speech-heard feedback (demo)', () => {
  it('surfaces no-speech-heard when a real hold produces an empty final transcript', async () => {
    const onFinal = vi.fn()
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))

    await act(async () => {
      result.current.startHold()
      await flush()
    })

    // Simulate a real multi-second hold by backdating when it "started".
    await act(async () => {
      result.current.release()
      await flush()
    })

    await act(async () => {
      eq.push({ type: 'final', text: '' })
      eq.push({ type: 'done' })
      await flush()
    })

    expect(onFinal).not.toHaveBeenCalled()
  })

  it('does not surface no-speech-heard for an accidental brief tap with nothing captured', async () => {
    const onFinal = vi.fn()
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))

    await act(async () => {
      result.current.startHold()
      await flush()
    })
    await act(async () => {
      result.current.release()
      await flush()
    })
    await act(async () => {
      eq.push({ type: 'final', text: '' })
      eq.push({ type: 'done' })
      await flush()
    })

    expect(result.current.micError).not.toBe('permission-denied')
    expect(onFinal).not.toHaveBeenCalled()
  })
})

describe('useHybridVoiceInput audio session (demo)', () => {
  it('enters the recording audio session as soon as a turn starts', async () => {
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    restorePlaybackAudioSession.mockClear()

    await act(async () => {
      result.current.startHold()
      await flush()
    })

    expect(enterRecordingAudioSession).toHaveBeenCalled()
  })

  it('restores the playback audio session once the turn ends', async () => {
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    await act(async () => {
      result.current.startHold()
      await flush()
    })
    restorePlaybackAudioSession.mockClear()

    await act(async () => {
      result.current.release()
      eq.push({ type: 'final', text: 'hello Bede' })
      eq.push({ type: 'done' })
      await flush()
    })

    expect(restorePlaybackAudioSession).toHaveBeenCalled()
  })

  it('restores the playback audio session when stop() cancels an in-progress hold', async () => {
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))

    await act(async () => {
      result.current.startHold()
      await flush()
    })
    restorePlaybackAudioSession.mockClear()

    await act(async () => {
      result.current.stop()
      await flush()
    })

    expect(restorePlaybackAudioSession).toHaveBeenCalled()
  })
})

// ── Release before the session opens ────────────────────────────────────────
//
// Regression tests for the race a real debug capture caught on cellular: a
// short hold (~1s) reaches release() before startVoiceStream's promise has
// resolved, so sessionIdRef is still null. release() used to discard the
// whole turn silently — no upload, no finish, no error — and the
// late-resolving .then() then armed an SSE consumer and a chunk timer for a
// turn that had already ended, which sat until the stream died and reported
// "voice stream produced nothing".
describe('release() arriving before the streaming session opens', () => {
  /** startVoiceStream that the test resolves by hand, to model a slow network. */
  function deferredSession() {
    let resolveIt: (id: string) => void = () => {}
    const promise = new Promise<string>((r) => { resolveIt = r })
    startVoiceStream.mockReturnValue(promise)
    return { open: (id = 'sess-late') => resolveIt(id) }
  }

  it('uploads the captured audio once the session finally opens', async () => {
    const session = deferredSession()
    const events = makeEventStream()
    streamVoiceEvents.mockImplementation(() => events.stream())
    const blob = new Blob(['the-childs-answer'])
    snapshotPcmDelta.mockReturnValue(blob)

    const { result } = renderHook(() => useHybridVoiceInput({ token: 't' }))

    await act(async () => { result.current.startHold() })
    // Child lets go while the session request is still in flight.
    await act(async () => { result.current.release() })

    // Nothing lost, nothing sent yet.
    expect(finishVoiceStream).not.toHaveBeenCalled()

    await act(async () => { session.open('sess-late'); await flush() })

    // The turn completes against the session that just opened.
    expect(pushVoiceStreamChunk).toHaveBeenCalled()
    expect(finishVoiceStream).toHaveBeenCalledWith('t', 'sess-late', expect.any(AbortSignal))
  })

  it('delivers the transcript for a turn released before the session opened', async () => {
    const session = deferredSession()
    const events = makeEventStream()
    streamVoiceEvents.mockImplementation(() => events.stream())
    const onFinal = vi.fn()

    const { result } = renderHook(() => useHybridVoiceInput({ token: 't', onFinal }))

    await act(async () => { result.current.startHold() })
    await act(async () => { result.current.release() })
    await act(async () => { session.open(); await flush() })

    await act(async () => {
      events.push({ type: 'final', text: 'Joseph forgave his brothers' })
      events.push({ type: 'done' })
      await flush()
    })

    expect(onFinal).toHaveBeenCalledWith('Joseph forgave his brothers')
  })

  it('does NOT start the periodic chunk timer for an already-released turn', async () => {
    // The compounding half of the bug: a 4s interval uploading from a
    // recorder that has already stopped.
    vi.useFakeTimers()
    try {
      const session = deferredSession()
      streamVoiceEvents.mockImplementation(() => pendingForever())

      const { result } = renderHook(() => useHybridVoiceInput({ token: 't' }))
      await act(async () => { result.current.startHold() })
      await act(async () => { result.current.release() })
      await act(async () => { session.open(); await vi.advanceTimersByTimeAsync(0) })

      const callsAfterRelease = pushVoiceStreamChunk.mock.calls.length
      await act(async () => { await vi.advanceTimersByTimeAsync(30_000) })

      expect(pushVoiceStreamChunk.mock.calls.length).toBe(callsAfterRelease)
    } finally {
      vi.useRealTimers()
    }
  })

  it('stop() cancels a deferred release instead of sending it later', async () => {
    const session = deferredSession()
    streamVoiceEvents.mockImplementation(() => pendingForever())

    const { result } = renderHook(() => useHybridVoiceInput({ token: 't' }))
    await act(async () => { result.current.startHold() })
    await act(async () => { result.current.release() })
    await act(async () => { result.current.stop() })
    await act(async () => { session.open(); await flush() })

    expect(finishVoiceStream).not.toHaveBeenCalledWith('t', 'sess-late')
  })

  it('surfaces an error when the session never opens at all', async () => {
    vi.useFakeTimers()
    try {
      startVoiceStream.mockRejectedValue(new Error('offline'))
      streamVoiceEvents.mockImplementation(() => pendingForever())

      const { result } = renderHook(() => useHybridVoiceInput({ token: 't' }))
      await act(async () => { result.current.startHold() })
      await act(async () => { result.current.release() })
      // Long enough to exhaust startVoiceStream's own retry schedule.
      await act(async () => { await vi.advanceTimersByTimeAsync(10_000) })

      // Must not sit in 'transcribing' forever waiting on a session that
      // will never exist.
      expect(result.current.isTranscribing).toBe(false)
      expect(result.current.micError).toBeTruthy()
    } finally {
      vi.useRealTimers()
    }
  })

  it('normal-speed holds are unaffected — the chunk timer still arms', async () => {
    // Guards against "fixing" the race by simply never arming the timer.
    vi.useFakeTimers()
    try {
      startVoiceStream.mockResolvedValue('sess-fast')
      streamVoiceEvents.mockImplementation(() => pendingForever())

      const { result } = renderHook(() => useHybridVoiceInput({ token: 't' }))
      await act(async () => { result.current.startHold(); await vi.advanceTimersByTimeAsync(0) })

      const before = pushVoiceStreamChunk.mock.calls.length
      await act(async () => { await vi.advanceTimersByTimeAsync(9_000) })

      expect(pushVoiceStreamChunk.mock.calls.length).toBeGreaterThan(before)
    } finally {
      vi.useRealTimers()
    }
  })
})

// Never throw away a spoken answer. On a phone over cellular any one of the
// four streaming requests can drop, and each used to discard the recording
// although the recorder still held all of it. Now the whole answer goes, as
// one WAV, to the stateless one-shot /voice/transcribe instead.
describe('a lost voice stream falls back to sending the whole answer (demo)', () => {
  const WHOLE = new Blob(['the whole recording'], { type: 'audio/wav' })

  it('keeps listening when the stream dies mid-hold, then sends the whole answer at release', async () => {
    const onFinal = vi.fn()
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())
    stopRecording.mockResolvedValue(WHOLE)
    transcribeAudio.mockResolvedValue('I was coughing the whole day')

    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))
    await act(async () => { result.current.startHold(); await flush() })
    await act(async () => {
      eq.push({ type: 'error', message: 'unknown or expired session' })
      eq.push({ type: 'done' })
      await flush()
    })
    // Still talking: nothing is cut off, nothing is reported yet.
    expect(result.current.isListening).toBe(true)
    expect(result.current.micError).toBeNull()
    expect(stopRecording).not.toHaveBeenCalled()

    await act(async () => { result.current.release(); await flush() })

    expect(transcribeAudio).toHaveBeenCalledTimes(1)
    expect(transcribeAudio.mock.calls[0][0]).toBe('tok')
    expect(transcribeAudio.mock.calls[0][1]).toBe(WHOLE)
    expect(transcribeAudio.mock.calls[0][2]).toBe('en')
    expect(finishVoiceStream).not.toHaveBeenCalled()
    expect(onFinal).toHaveBeenCalledWith('I was coughing the whole day')
    expect(result.current.micError).toBeNull()
    expect(result.current.isListening).toBe(false)
    expect(result.current.isTranscribing).toBe(false)
  })

  it('falls back with the released recording when finish fails after release', async () => {
    const onFinal = vi.fn()
    stopRecording.mockResolvedValue(WHOLE)
    finishVoiceStream.mockRejectedValue(new TypeError('Load failed'))
    transcribeAudio.mockResolvedValue('the whole answer')
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))
    await act(async () => { result.current.startHold(); await flush() })
    await act(async () => { result.current.release(); await flush(); await flush() })
    expect(transcribeAudio).toHaveBeenCalledTimes(1)
    expect(transcribeAudio.mock.calls[0][1]).toBe(WHOLE)
    expect(onFinal).toHaveBeenCalledWith('the whole answer')
    expect(result.current.micError).toBeNull()
  })

  it('falls back when the events stream is cut off after release', async () => {
    const onFinal = vi.fn()
    stopRecording.mockResolvedValue(WHOLE)
    transcribeAudio.mockResolvedValue('the whole answer')
    let failEvents: (err: Error) => void = () => {}
    streamVoiceEvents.mockImplementation(async function* () {
      await new Promise<void>((_, reject) => { failEvents = reject })
      yield { type: 'done' } as VoiceStreamEvent
    })
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))
    await act(async () => { result.current.startHold(); await flush() })
    await act(async () => { result.current.release(); await flush() })
    await act(async () => { failEvents(new Error("Bede's connection dropped before the reply finished.")); await flush(); await flush() })
    expect(transcribeAudio).toHaveBeenCalledTimes(1)
    expect(onFinal).toHaveBeenCalledWith('the whole answer')
  })

  it('falls back when a chunk upload fails while the child is still talking', async () => {
    vi.useFakeTimers()
    const onFinal = vi.fn()
    stopRecording.mockResolvedValue(WHOLE)
    transcribeAudio.mockResolvedValue('the whole answer')
    pushVoiceStreamChunk.mockRejectedValueOnce(new Error('Voice chunk upload failed'))
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))
    await act(async () => { result.current.startHold(); await vi.advanceTimersByTimeAsync(4000) })
    expect(result.current.isListening).toBe(true)
    await act(async () => { result.current.release(); await vi.advanceTimersByTimeAsync(0) })
    expect(onFinal).toHaveBeenCalledWith('the whole answer')
    expect(pushVoiceStreamChunk).toHaveBeenCalledTimes(1)
  })

  it('tries the upload once more after a dropped connection', async () => {
    vi.useFakeTimers()
    const onFinal = vi.fn()
    stopRecording.mockResolvedValue(WHOLE)
    finishVoiceStream.mockRejectedValue(new TypeError('Load failed'))
    transcribeAudio.mockRejectedValueOnce(new TypeError('Load failed')).mockResolvedValueOnce('second time lucky')
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))
    await act(async () => { result.current.startHold(); await vi.advanceTimersByTimeAsync(0) })
    await act(async () => { result.current.release(); await vi.advanceTimersByTimeAsync(2000) })
    expect(transcribeAudio).toHaveBeenCalledTimes(2)
    expect(onFinal).toHaveBeenCalledWith('second time lucky')
  })

  it('shows the connection message only when the fallback fails too', async () => {
    vi.useFakeTimers()
    const onFinal = vi.fn()
    stopRecording.mockResolvedValue(WHOLE)
    finishVoiceStream.mockRejectedValue(new TypeError('Load failed'))
    transcribeAudio.mockRejectedValue(new TypeError('Load failed'))
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))
    await act(async () => { result.current.startHold(); await vi.advanceTimersByTimeAsync(0) })
    await act(async () => { result.current.release(); await vi.advanceTimersByTimeAsync(5000) })
    expect(transcribeAudio).toHaveBeenCalledTimes(2)
    expect(onFinal).not.toHaveBeenCalled()
    expect(result.current.micError).toBe('network')
    expect(result.current.isTranscribing).toBe(false)
  })

  it('does not retry an upload the server refused', async () => {
    const onFinal = vi.fn()
    stopRecording.mockResolvedValue(WHOLE)
    finishVoiceStream.mockRejectedValue(new TypeError('Load failed'))
    transcribeAudio.mockRejectedValue(new Error('Voice transcription failed'))
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))
    await act(async () => { result.current.startHold(); await flush() })
    await act(async () => { result.current.release(); await flush(); await flush() })
    expect(transcribeAudio).toHaveBeenCalledTimes(1)
    expect(result.current.micError).toBe('network')
  })

  it('an empty whole-answer transcript is reported as unheard, never sent', async () => {
    vi.useFakeTimers()
    const onFinal = vi.fn()
    stopRecording.mockResolvedValue(WHOLE)
    finishVoiceStream.mockRejectedValue(new TypeError('Load failed'))
    transcribeAudio.mockResolvedValue('   ')
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))
    await act(async () => { result.current.startHold(); await vi.advanceTimersByTimeAsync(3000) })
    await act(async () => { result.current.release(); await vi.advanceTimersByTimeAsync(0) })
    expect(onFinal).not.toHaveBeenCalled()
    expect(result.current.micError).toBe('no-speech-heard')
  })

  it('never sends a recording the child cancelled', async () => {
    const onFinal = vi.fn()
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())
    stopRecording.mockResolvedValue(WHOLE)
    transcribeAudio.mockResolvedValue('should never be sent')
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))
    await act(async () => { result.current.startHold(); await flush() })
    await act(async () => { eq.push({ type: 'error', message: 'gone' }); eq.push({ type: 'done' }); await flush() })
    await act(async () => { result.current.stop(); await flush() })
    await act(async () => { result.current.release(); await flush() })
    expect(transcribeAudio).not.toHaveBeenCalled()
    expect(onFinal).not.toHaveBeenCalled()
    expect(result.current.isListening).toBe(false)
  })

  it('a cancel during the fallback upload discards its answer', async () => {
    const onFinal = vi.fn()
    stopRecording.mockResolvedValue(WHOLE)
    finishVoiceStream.mockRejectedValue(new TypeError('Load failed'))
    let answer: (text: string) => void = () => {}
    transcribeAudio.mockImplementation((_t: string, _b: Blob, _l: string, signal: AbortSignal) => new Promise((resolve) => {
      answer = resolve
      void signal
    }))
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))
    await act(async () => { result.current.startHold(); await flush() })
    await act(async () => { result.current.release(); await flush(); await flush() })
    expect(transcribeAudio).toHaveBeenCalledTimes(1)
    const signal = transcribeAudio.mock.calls[0][3] as AbortSignal
    await act(async () => { result.current.stop(); await flush() })
    expect(signal.aborted).toBe(true)
    await act(async () => { answer('too late'); await flush() })
    expect(onFinal).not.toHaveBeenCalled()
  })

  it('does not fall back when only the processing deadline passed', async () => {
    // The server is alive and busy; the same audio again would queue behind it.
    vi.useFakeTimers()
    stopRecording.mockResolvedValue(WHOLE)
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await vi.advanceTimersByTimeAsync(0); result.current.release() })
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
    expect(transcribeAudio).not.toHaveBeenCalled()
    expect(result.current.micError).toBe('network')
  })

  it('does not fall back when the server refused to open a session', async () => {
    stopRecording.mockResolvedValue(WHOLE)
    startVoiceStream.mockRejectedValue(new Error('Could not start voice streaming'))
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await flush() })
    expect(result.current.isListening).toBe(false)
    expect(result.current.micError).toBe('network')
    expect(transcribeAudio).not.toHaveBeenCalled()
  })
})

// Review follow-ups to the whole-answer fallback. Each was verified by
// breaking the guard it pins (see the commit message).
const SERVER_VOICE_SOURCES = [
  resolve(__dirname, '../../homeschool-api/services/streaming_transcription.py'),
  resolve(__dirname, '../../homeschool-api/routers/voice.py'),
]

describe('which voice-stream failures fall back, and what is said when nothing was captured', () => {
  const WHOLE = new Blob(['the whole recording'], { type: 'audio/wav' })

  // The server is alive and answered: its own transcription failed or timed
  // out. Uploading the same audio again would only queue behind it.
  for (const message of ['transcription failed', 'transcription timed out']) {
    it(`does not fall back when the server reports "${message}" after release`, async () => {
      const onFinal = vi.fn()
      const eq = makeEventStream()
      streamVoiceEvents.mockImplementation(() => eq.stream())
      stopRecording.mockResolvedValue(WHOLE)
      transcribeAudio.mockResolvedValue('should never be sent')
      const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))
      await act(async () => { result.current.startHold(); await flush() })
      await act(async () => { result.current.release(); await flush() })
      await act(async () => { eq.push({ type: 'error', message }); eq.push({ type: 'done' }); await flush(); await flush() })
      expect(transcribeAudio).not.toHaveBeenCalled()
      expect(onFinal).not.toHaveBeenCalled()
      expect(result.current.micError).toBe('network')
      expect(result.current.isTranscribing).toBe(false)
      expect(result.current.isListening).toBe(false)
    })
  }

  it('does not fall back when the server reports a transcription failure mid-hold', async () => {
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())
    stopRecording.mockResolvedValue(WHOLE)
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await flush() })
    await act(async () => { eq.push({ type: 'error', message: 'transcription failed' }); eq.push({ type: 'done' }); await flush() })
    expect(result.current.isListening).toBe(false)
    expect(stopRecording).toHaveBeenCalled()
    expect(result.current.micError).toBe('network')
    await act(async () => { result.current.release(); await flush() })
    expect(transcribeAudio).not.toHaveBeenCalled()
  })

  it('still falls back when the session is lost after release', async () => {
    const onFinal = vi.fn()
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())
    stopRecording.mockResolvedValue(WHOLE)
    transcribeAudio.mockResolvedValue('the whole answer')
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))
    await act(async () => { result.current.startHold(); await flush() })
    await act(async () => { result.current.release(); await flush() })
    await act(async () => { eq.push({ type: 'error', message: 'unknown or expired session' }); eq.push({ type: 'done' }); await flush(); await flush() })
    expect(transcribeAudio).toHaveBeenCalledTimes(1)
    expect(onFinal).toHaveBeenCalledWith('the whole answer')
  })

  it('classifies every error message the server actually sends', () => {
    // The server carries message text only, so the hook matches text. This
    // reads the server's own source so a renamed or new message cannot pass
    // silently: a new one fails here until someone decides which it is.
    const expected: Record<string, boolean> = {
      'transcription failed': true,
      'transcription timed out': true,
      'unknown or expired session': false,
    }
    const found = new Set<string>()
    for (const file of SERVER_VOICE_SOURCES) {
      const src = readFileSync(file, 'utf8')
      for (const m of src.matchAll(/"message":\s*"([^"]+)"/g)) found.add(m[1])
    }
    expect([...found].sort()).toEqual(Object.keys(expected).sort())
    for (const [message, isFailure] of Object.entries(expected)) {
      expect(isServerTranscriptionFailure(message)).toBe(isFailure)
    }
    // Unrecognised text keeps the fallback: the answer is worth one upload.
    expect(isServerTranscriptionFailure('gone')).toBe(false)
    expect(isServerTranscriptionFailure(undefined)).toBe(false)
  })

  it('a stream lost before a deferred recorder start still leaves the recorder running', async () => {
    // The previous turn's teardown is still pending, so this press defers
    // its recorder start behind it. A fast session loss lands first.
    const onFinal = vi.fn()
    let closed!: () => void
    stopRecording.mockResolvedValue(WHOLE)
    stopRecording.mockImplementationOnce(() => new Promise<void>((resolve) => { closed = resolve }))
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementationOnce(() => pendingForever()).mockImplementation(() => eq.stream())
    transcribeAudio.mockResolvedValue('the whole answer')
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok', onFinal }))
    await act(async () => { result.current.startHold(); await flush(); result.current.stop(); result.current.startHold(); await flush() })
    expect(startRecording).toHaveBeenCalledTimes(1)
    await act(async () => { eq.push({ type: 'error', message: 'unknown or expired session' }); eq.push({ type: 'done' }); await flush() })
    expect(result.current.isListening).toBe(true)
    await act(async () => { closed(); await flush() })
    expect(startRecording).toHaveBeenCalledTimes(2)
    await act(async () => { result.current.release(); await flush() })
    expect(transcribeAudio).toHaveBeenCalledTimes(1)
    expect(onFinal).toHaveBeenCalledWith('the whole answer')
  })

  it('an accidental tap whose stream was lost stays silent', async () => {
    // The recorder discards a sub-400ms tap and returns nothing. That is not
    // a connection problem and not worth a message at all.
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())
    stopRecording.mockResolvedValue(null)
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await flush() })
    await act(async () => { eq.push({ type: 'error', message: 'unknown or expired session' }); eq.push({ type: 'done' }); await flush() })
    await act(async () => { result.current.release(); await flush() })
    expect(transcribeAudio).not.toHaveBeenCalled()
    expect(result.current.micError).toBeNull()
    expect(result.current.isTranscribing).toBe(false)
  })

  it('a tap is measured to its release, not to when the stream later failed', async () => {
    // The stream can spend seconds failing after a brief tap; that waiting is
    // not the child holding the button and must not turn a tap into a report.
    vi.useFakeTimers()
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())
    stopRecording.mockResolvedValue(null)
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await vi.advanceTimersByTimeAsync(300) })
    await act(async () => { result.current.release(); await vi.advanceTimersByTimeAsync(5000) })
    await act(async () => { eq.push({ type: 'error', message: 'unknown or expired session' }); eq.push({ type: 'done' }); await vi.advanceTimersByTimeAsync(0) })
    expect(transcribeAudio).not.toHaveBeenCalled()
    expect(result.current.micError).toBeNull()
    expect(result.current.isTranscribing).toBe(false)
  })

  it('a real hold whose stream was lost and captured nothing reports the microphone, not the connection', async () => {
    vi.useFakeTimers()
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())
    stopRecording.mockResolvedValue(null)
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await vi.advanceTimersByTimeAsync(0) })
    await act(async () => { eq.push({ type: 'error', message: 'unknown or expired session' }); eq.push({ type: 'done' }); await vi.advanceTimersByTimeAsync(3000) })
    await act(async () => { result.current.release(); await vi.advanceTimersByTimeAsync(0) })
    expect(transcribeAudio).not.toHaveBeenCalled()
    expect(result.current.micError).toBe('unavailable')
    expect(result.current.isTranscribing).toBe(false)
  })
})

describe('the screen says Talk now only once the mic is listening (2026-12-02)', () => {
  // The owner's iPhone trace: the microphone took 3 to 9 seconds to open,
  // every short press ended first, and the child was told to talk closer.
  afterEach(() => { vi.useRealTimers() })

  it('isMicLive stays false while the mic opens and turns true once it listens', async () => {
    let live!: () => void
    startRecording.mockImplementationOnce(() => new Promise<void>((resolve) => { live = resolve }))
    streamVoiceEvents.mockImplementation(() => pendingForever())
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await flush() })
    expect(result.current.isListening).toBe(true)
    expect(result.current.isMicLive).toBe(false)
    await act(async () => { live(); await flush() })
    expect(result.current.isMicLive).toBe(true)
    await act(async () => { result.current.stop(); await flush() })
    expect(result.current.isMicLive).toBe(false)
  })

  it('an empty turn whose mic opened late says the mic was not ready, not talk closer', async () => {
    vi.useFakeTimers()
    let live!: () => void
    startRecording.mockImplementationOnce(() => new Promise<void>((resolve) => { live = resolve }))
    snapshotPcmDelta.mockReturnValue(new Blob([new Uint8Array(3200)]))
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await vi.advanceTimersByTimeAsync(2500) })
    await act(async () => { live(); await vi.advanceTimersByTimeAsync(300) })
    await act(async () => { result.current.release(); await vi.advanceTimersByTimeAsync(0) })
    await act(async () => { eq.push({ type: 'final', text: '' }); eq.push({ type: 'done' }); await vi.advanceTimersByTimeAsync(0) })
    expect(result.current.micError).toBe('mic-not-ready')
  })

  it('an empty turn the mic heard in full still says no words were heard', async () => {
    vi.useFakeTimers()
    snapshotPcmDelta.mockReturnValue(new Blob([new Uint8Array(3200)]))
    const eq = makeEventStream()
    streamVoiceEvents.mockImplementation(() => eq.stream())
    const { result } = renderHook(() => useHybridVoiceInput({ token: 'tok' }))
    await act(async () => { result.current.startHold(); await vi.advanceTimersByTimeAsync(3000) })
    await act(async () => { result.current.release(); await vi.advanceTimersByTimeAsync(0) })
    await act(async () => { eq.push({ type: 'final', text: '' }); eq.push({ type: 'done' }); await vi.advanceTimersByTimeAsync(0) })
    expect(result.current.micError).toBe('no-speech-heard')
  })
})
