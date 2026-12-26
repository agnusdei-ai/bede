/**
 * Regression coverage for a real risk surfaced during walkie-talkie manual
 * testing: an accidental micro-tap (a misfired press-release, a stray touch)
 * that starts and stops the recorder almost instantly was still being sent
 * to Whisper for transcription. Whisper is documented to hallucinate
 * plausible-looking text on silence/near-silence rather than returning
 * empty — that hallucinated text then slips right past the "only send
 * non-empty transcripts" guard upstream (useHybridVoiceInput's release()),
 * producing what looks like a phantom reply to a question nobody asked.
 * MIN_RECORDING_MS (see useVoiceRecorder.ts) discards recordings that short
 * before they ever reach transcription.
 *
 * Also covers the raw-PCM capture path itself (ScriptProcessorNode →
 * Float32Array chunks → WAV) added to replace the old MediaRecorder →
 * decodeAudioData round trip, which iOS Safari could silently fail to
 * complete for its own MediaRecorder output.
 */
import { act, renderHook } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useVoiceRecorder } from './useVoiceRecorder'
import { useHybridVoiceInput } from './useHybridVoiceInput'

class FakeGainNode {
  gain = { value: 1 }
  connect = vi.fn()
  disconnect = vi.fn()
}

class FakeScriptProcessorNode {
  onaudioprocess: ((e: { inputBuffer: { getChannelData: (ch: number) => Float32Array } }) => void) | null = null
  connect = vi.fn()
  disconnect = vi.fn()
}

class FakeAnalyserNode {
  fftSize = 0
  frequencyBinCount = 4
  getByteFrequencyData(arr: Uint8Array) {
    arr.fill(0)
  }
}

class FakeAudioContext {
  sampleRate = 44100
  destination = {}
  createMediaStreamSource() {
    return { connect: vi.fn() }
  }
  createAnalyser() {
    return new FakeAnalyserNode()
  }
  createScriptProcessor() {
    return new FakeScriptProcessorNode()
  }
  createGain() {
    return new FakeGainNode()
  }
  close = vi.fn(async () => {})
}

beforeEach(() => {
  vi.useFakeTimers()

  const fakeTrack = { stop: vi.fn() }
  const fakeStream = { getTracks: () => [fakeTrack] } as unknown as MediaStream

  ;(navigator as any).mediaDevices = {
    getUserMedia: vi.fn(async () => fakeStream),
  }
  ;(window as any).AudioContext = FakeAudioContext as any
  // requestAnimationFrame/cancelAnimationFrame aren't polyfilled in jsdom by default.
  ;(window as any).requestAnimationFrame = vi.fn(() => 1)
  ;(window as any).cancelAnimationFrame = vi.fn()
})

afterEach(() => {
  vi.useRealTimers()
})

describe('useVoiceRecorder minimum-duration guard', () => {
  it('skips transcription for a recording shorter than the minimum duration', async () => {
    const onComplete = vi.fn()
    const { result } = renderHook(() => useVoiceRecorder({ onComplete }))

    await act(async () => {
      await result.current.startRecording()
    })
    // An accidental micro-tap: started and stopped almost instantly.
    act(() => vi.advanceTimersByTime(50))
    await act(async () => {
      await result.current.stopRecording()
    })

    expect(onComplete).not.toHaveBeenCalled()
  })

  it('still transcribes a recording at or above the minimum duration', async () => {
    const onComplete = vi.fn()
    const { result } = renderHook(() => useVoiceRecorder({ onComplete }))

    await act(async () => {
      await result.current.startRecording()
    })
    act(() => vi.advanceTimersByTime(500))
    await act(async () => {
      await result.current.stopRecording()
    })

    expect(onComplete).toHaveBeenCalledTimes(1)
    const wavBlob = onComplete.mock.calls[0][0] as Blob
    expect(wavBlob.type).toBe('audio/wav')
  })
})

describe('useVoiceRecorder raw PCM capture', () => {
  it('captures audio directly off the live graph (no MediaRecorder/decodeAudioData round trip) and encodes it into the WAV passed to onComplete', async () => {
    const onComplete = vi.fn()
    const { result } = renderHook(() => useVoiceRecorder({ onComplete }))

    let processor: FakeScriptProcessorNode | undefined
    const originalCreate = FakeAudioContext.prototype.createScriptProcessor
    FakeAudioContext.prototype.createScriptProcessor = function (this: FakeAudioContext) {
      processor = new FakeScriptProcessorNode()
      return processor
    }

    await act(async () => {
      await result.current.startRecording()
    })

    // Simulate two buffers of captured audio arriving while recording.
    const fakeChannelData = new Float32Array(4096).fill(0.5)
    act(() => {
      processor?.onaudioprocess?.({ inputBuffer: { getChannelData: () => fakeChannelData } })
      processor?.onaudioprocess?.({ inputBuffer: { getChannelData: () => fakeChannelData } })
    })

    act(() => vi.advanceTimersByTime(500))
    await act(async () => {
      await result.current.stopRecording()
    })

    expect(onComplete).toHaveBeenCalledTimes(1)
    const wavBlob = onComplete.mock.calls[0][0] as Blob
    // 44-byte WAV header + 2 buffers of 4096 samples * 2 bytes/sample
    // (resampled from 44100 → 16000, so smaller than the raw capture, but
    // still comfortably larger than an empty/header-only WAV).
    expect(wavBlob.size).toBeGreaterThan(44)

    FakeAudioContext.prototype.createScriptProcessor = originalCreate
  })
})

describe('useVoiceRecorder re-entrant stopRecording (iOS Safari duplicate release)', () => {
  it('does not double-process the same recording when stopRecording is called again before the first call\'s audioCtx.close() resolves', async () => {
    // Regression test for a real bug: release() in useHybridVoiceInput can
    // fire twice for one press on iOS Safari while mode is still
    // 'recording' (nothing there moves mode away from 'recording' until
    // THIS hook's own onComplete callback runs). stopRecording() used to
    // leave processorRef/audioCtxRef/streamRef populated across its
    // `await audioCtx.close()` call, so a second overlapping call would
    // read those same non-null refs, pass the null-guard, and re-encode +
    // re-send the exact same captured audio a second time — the child's
    // one spoken turn showing up twice, back to back, with identical text.
    const onComplete = vi.fn()
    const { result } = renderHook(() => useVoiceRecorder({ onComplete }))

    await act(async () => {
      await result.current.startRecording()
    })
    act(() => vi.advanceTimersByTime(500))

    // Fire the calls back to back, without awaiting the first one before
    // starting the second — this is what reproduces the race: the first
    // call's synchronous prefix (through the ref-nulling) runs to
    // completion before the second call starts, but the first call's
    // `await audioCtx.close()` hasn't resolved yet when it does.
    await act(async () => {
      const first = result.current.stopRecording()
      const second = result.current.stopRecording()
      await Promise.all([first, second])
    })

    expect(onComplete).toHaveBeenCalledTimes(1)
  })
})

describe('useVoiceRecorder mic prewarming (iOS Safari user-gesture requirement)', () => {
  it('reuses the stream opened by prewarm() instead of calling getUserMedia() again in startRecording', async () => {
    const { result } = renderHook(() => useVoiceRecorder({}))

    act(() => {
      result.current.prewarm()
    })
    // The prewarm getUserMedia() call is async even though it's *initiated*
    // synchronously — flush it before startRecording tries to consume it.
    await act(async () => {})
    expect(navigator.mediaDevices.getUserMedia).toHaveBeenCalledTimes(1)

    await act(async () => {
      await result.current.startRecording()
    })

    // startRecording must NOT have requested a second stream — a second,
    // later getUserMedia() call is exactly the case that's unreliable on
    // iOS Safari once the original user gesture has passed.
    expect(navigator.mediaDevices.getUserMedia).toHaveBeenCalledTimes(1)
  })

  it('stops the prewarmed stream\'s tracks when cancelPrewarm is called before it is ever used', async () => {
    const { result } = renderHook(() => useVoiceRecorder({}))

    act(() => {
      result.current.prewarm()
    })
    await act(async () => {})

    const fakeStream = await (navigator.mediaDevices.getUserMedia as ReturnType<typeof vi.fn>).mock.results[0].value
    act(() => {
      result.current.cancelPrewarm()
    })
    await act(async () => {})

    expect(fakeStream.getTracks()[0].stop).toHaveBeenCalledTimes(1)
  })

  it('still works when startRecording is called with no prior prewarm (falls back to a fresh request)', async () => {
    const onComplete = vi.fn()
    const { result } = renderHook(() => useVoiceRecorder({ onComplete }))

    await act(async () => {
      await result.current.startRecording()
    })
    expect(navigator.mediaDevices.getUserMedia).toHaveBeenCalledTimes(1)

    act(() => vi.advanceTimersByTime(500))
    await act(async () => {
      await result.current.stopRecording()
    })
    expect(onComplete).toHaveBeenCalledTimes(1)
  })
})

describe('useVoiceRecorder getStream() success-path timing', () => {
  // The failure path already logged which getUserMedia() rejection occurred
  // — the success path had no timing signal at all, so a "missing the start
  // of speech" report had no way to show how long getUserMedia() itself took
  // to resolve before the audio graph actually went live.
  it('logs how long getUserMedia() took to resolve on success', async () => {
    const { getDebugEntries, clearDebugEntries } = await import('./debugBus')
    clearDebugEntries()
    const { result } = renderHook(() => useVoiceRecorder({}))

    await act(async () => {
      await result.current.startRecording()
    })

    const messages = getDebugEntries().map((e) => e.message)
    expect(messages.some((m) => /getStream\(\) resolved in \d+ms/.test(m))).toBe(true)
  })

  it('logs the same timing signal for a prewarm() call, not just a cold startRecording()', async () => {
    const { getDebugEntries, clearDebugEntries } = await import('./debugBus')
    clearDebugEntries()
    const { result } = renderHook(() => useVoiceRecorder({}))

    act(() => {
      result.current.prewarm()
    })
    await act(async () => {})

    const messages = getDebugEntries().map((e) => e.message)
    expect(messages.some((m) => /getStream\(\) resolved in \d+ms/.test(m))).toBe(true)
  })
})

describe('useVoiceRecorder getUserMedia failure reporting', () => {
  // Regression coverage for a real gap: getUserMedia() rejecting used to be
  // swallowed into a bare console.error with no way for a caller to know —
  // startRecording just returned early (`if (!stream) return`), leaving
  // whatever mode useHybridVoiceInput had already set (e.g. 'recording')
  // stuck forever with no event ever telling it to go back to idle.

  it('classifies NotAllowedError as permission-denied', async () => {
    ;(navigator as any).mediaDevices.getUserMedia = vi.fn(async () => {
      throw new DOMException('Permission denied', 'NotAllowedError')
    })
    const onError = vi.fn()
    const { result } = renderHook(() => useVoiceRecorder({ onError }))

    await act(async () => {
      await result.current.startRecording()
    })

    expect(onError).toHaveBeenCalledWith('permission-denied')
  })

  it('classifies the legacy PermissionDeniedError name as permission-denied too', async () => {
    ;(navigator as any).mediaDevices.getUserMedia = vi.fn(async () => {
      throw new DOMException('Permission denied', 'PermissionDeniedError')
    })
    const onError = vi.fn()
    const { result } = renderHook(() => useVoiceRecorder({ onError }))

    await act(async () => {
      await result.current.startRecording()
    })

    expect(onError).toHaveBeenCalledWith('permission-denied')
  })

  it('classifies any other getUserMedia failure as unavailable', async () => {
    ;(navigator as any).mediaDevices.getUserMedia = vi.fn(async () => {
      throw new DOMException('No microphone found', 'NotFoundError')
    })
    const onError = vi.fn()
    const { result } = renderHook(() => useVoiceRecorder({ onError }))

    await act(async () => {
      await result.current.startRecording()
    })

    expect(onError).toHaveBeenCalledWith('unavailable')
  })

  it('does not start recording (isRecording stays false) after a getUserMedia failure', async () => {
    ;(navigator as any).mediaDevices.getUserMedia = vi.fn(async () => {
      throw new DOMException('Permission denied', 'NotAllowedError')
    })
    const { result } = renderHook(() => useVoiceRecorder({}))

    await act(async () => {
      await result.current.startRecording()
    })

    expect(result.current.isRecording).toBe(false)
  })
})

describe('useVoiceRecorder retries fresh getUserMedia when a prewarmed stream failed', () => {
  // Regression test for a real reported bug: prewarm() opens its
  // getUserMedia() stream in parallel with native Web Speech Recognition's
  // own internal mic capture at the start of a hold. On some devices those
  // two contend and prewarm's call rejects (e.g. NotReadableError) — a
  // transient race, not a real "no mic" situation. By the time the fallback
  // actually needs the mic (seconds later, after native has stalled out and
  // released its own grab), that contention has typically cleared. But
  // startRecording() used to reuse the stale, already-failed prewarm promise
  // (a settled promise is truthy, so `??` never fell through to a fresh
  // call) and give up outright — turning a one-off race into a hard,
  // silent failure for the whole press, with no retry ever attempted.
  it('retries getUserMedia() fresh and succeeds once the contention has cleared', async () => {
    const fakeTrack = { stop: vi.fn() }
    const fakeStream = { getTracks: () => [fakeTrack] } as unknown as MediaStream
    const getUserMedia = vi
      .fn()
      .mockRejectedValueOnce(new DOMException('Device in use', 'NotReadableError'))
      .mockResolvedValueOnce(fakeStream)
    ;(navigator as any).mediaDevices.getUserMedia = getUserMedia

    const onComplete = vi.fn()
    const onError = vi.fn()
    const { result } = renderHook(() => useVoiceRecorder({ onComplete, onError }))

    act(() => {
      result.current.prewarm()
    })
    // Flush the failed prewarm attempt before the fallback ever asks for it.
    // It must stay silent — see the second describe block below for why a
    // second, later regression made this assertion just as load-bearing as
    // the retry-succeeds behavior this test was originally written for.
    await act(async () => {})
    expect(onError).not.toHaveBeenCalled()

    await act(async () => {
      await result.current.startRecording()
    })

    expect(getUserMedia).toHaveBeenCalledTimes(2)
    expect(result.current.isRecording).toBe(true)
    // The turn succeeded end to end — nothing about the failed prewarm
    // attempt underneath it should ever have reached the child.
    expect(onError).not.toHaveBeenCalled()

    act(() => vi.advanceTimersByTime(500))
    await act(async () => {
      await result.current.stopRecording()
    })
    expect(onComplete).toHaveBeenCalledTimes(1)
  })

  it('still reports unavailable if the retry also fails', async () => {
    const getUserMedia = vi.fn(async () => {
      throw new DOMException('Device in use', 'NotReadableError')
    })
    ;(navigator as any).mediaDevices.getUserMedia = getUserMedia

    const onError = vi.fn()
    const { result } = renderHook(() => useVoiceRecorder({ onError }))

    act(() => {
      result.current.prewarm()
    })
    await act(async () => {})

    await act(async () => {
      await result.current.startRecording()
    })

    expect(getUserMedia).toHaveBeenCalledTimes(2)
    // Exactly ONE report, not two: prewarm's own failure (report: false) and
    // startRecording()'s reuse of that same settled, already-null promise
    // (no second getUserMedia() call at all — see the `pending` line in
    // startRecording()) never call onError. Only the fresh retry — the
    // truly final attempt, with nothing left to fall back to — does.
    expect(onError).toHaveBeenCalledTimes(1)
    expect(onError).toHaveBeenCalledWith('unavailable')
    expect(result.current.isRecording).toBe(false)
  })
})

describe('a provisional getUserMedia() failure never reaches the child', () => {
  // The regression this session actually found: prewarm() is called from a
  // useEffect with no user gesture behind it at all (SocraticChat.tsx, the
  // instant it becomes the child's turn) — not just from mic contention with
  // a now-removed native SpeechRecognition path. On a browser enforcing the
  // gesture requirement, THAT call can fail on every single turn before the
  // child has touched anything. Before this fix, its failure and a real,
  // final press-time failure were indistinguishable: both called onError,
  // both showed "I can't hear you" — including, intermittently, on turns
  // where the child's own press then went on to succeed. See
  // useVoiceRecorder.ts's own comment on prewarm() for the full account.
  it('prewarm() alone never calls onError, no matter how it fails', async () => {
    const getUserMedia = vi.fn(async () => {
      throw new DOMException('blocked', 'NotAllowedError')
    })
    ;(navigator as any).mediaDevices.getUserMedia = getUserMedia

    const onError = vi.fn()
    const { result } = renderHook(() => useVoiceRecorder({ onError }))

    act(() => {
      result.current.prewarm()
    })
    await act(async () => {})

    expect(getUserMedia).toHaveBeenCalledTimes(1)
    expect(onError).not.toHaveBeenCalled()
  })

  it('a real press after a failed prewarm still reports its OWN failure', async () => {
    // The other half of the guarantee: silencing prewarm must not silence
    // an actual turn failure. A child who presses, and whose press itself
    // cannot reach the mic, still needs to be told.
    const getUserMedia = vi.fn(async () => {
      throw new DOMException('blocked', 'NotAllowedError')
    })
    ;(navigator as any).mediaDevices.getUserMedia = getUserMedia

    const onError = vi.fn()
    const { result } = renderHook(() => useVoiceRecorder({ onError }))

    act(() => {
      result.current.prewarm()
    })
    await act(async () => {})
    expect(onError).not.toHaveBeenCalled()

    await act(async () => {
      await result.current.startRecording()
    })

    expect(onError).toHaveBeenCalledTimes(1)
    expect(onError).toHaveBeenCalledWith('permission-denied')
  })
})

describe('useVoiceRecorder never leaves the microphone running without an owner', () => {
  it('the real hybrid hook retries after a canceled pending microphone request without stale errors', async () => {
    let rejectOld!: (reason: DOMException) => void
    const nextTrack = { stop: vi.fn() }
    const nextStream = { getTracks: () => [nextTrack] } as unknown as MediaStream
    navigator.mediaDevices.getUserMedia = vi.fn()
      .mockImplementationOnce(() => new Promise<MediaStream>((_, reject) => { rejectOld = reject }))
      .mockResolvedValue(nextStream)
    vi.stubGlobal('fetch', vi.fn(async (url: string) => url.endsWith('/start')
      ? new Response(JSON.stringify({ session_id: 'sample-session' }), { status: 200 })
      : new Response(new ReadableStream(), { status: 200 })))
    const source = vi.spyOn(FakeAudioContext.prototype, 'createMediaStreamSource')
    const { result, unmount } = renderHook(() => useHybridVoiceInput({ token: 'sample-token' }))
    try {
      await act(async () => { result.current.startHold(); await vi.advanceTimersByTimeAsync(0) })
      await act(async () => { result.current.release(); await vi.advanceTimersByTimeAsync(0) })
      // Let go before the mic was listening: the child is told to wait for
      // "Talk now", not that the microphone is broken (2026-12-02).
      expect(result.current.micError).toBe('mic-not-ready')
      await act(async () => { result.current.startHold(); await vi.advanceTimersByTimeAsync(0) })
      expect(source).toHaveBeenCalledExactlyOnceWith(nextStream)
      await act(async () => { rejectOld(new DOMException('Sample old denial', 'NotAllowedError')); await vi.advanceTimersByTimeAsync(0) })
      expect(result.current.isListening).toBe(true)
      expect(result.current.micError).toBeNull()
      expect(navigator.mediaDevices.getUserMedia).toHaveBeenCalledTimes(2)
      expect(nextTrack.stop).not.toHaveBeenCalled()
    } finally {
      unmount()
      await act(async () => { await vi.advanceTimersByTimeAsync(0) })
      source.mockRestore()
      vi.unstubAllGlobals()
    }
  })

  it.each(['initial', 'retry'])('ignores a canceled %s microphone failure after the next press succeeds', async (stage) => {
    let rejectOld!: (reason: DOMException) => void
    const pending = new Promise<MediaStream>((_, reject) => { rejectOld = reject })
    const nextTrack = { stop: vi.fn() }
    const nextStream = { getTracks: () => [nextTrack] } as unknown as MediaStream
    const failure = new DOMException('Sample denial', 'NotAllowedError')
    const getUserMedia = vi.fn()
    if (stage === 'retry') getUserMedia.mockRejectedValueOnce(failure)
    getUserMedia.mockImplementationOnce(() => pending).mockResolvedValue(nextStream)
    navigator.mediaDevices.getUserMedia = getUserMedia
    const onError = vi.fn()
    const { result } = renderHook(() => useVoiceRecorder({ onError }))
    let starting!: Promise<void>
    await act(async () => { starting = result.current.startRecording(); await Promise.resolve() })
    await act(async () => { await result.current.stopRecording(); await result.current.startRecording() })
    expect(result.current.isRecording).toBe(true)
    await act(async () => { rejectOld(failure); await starting })
    expect(getUserMedia).toHaveBeenCalledTimes(stage === 'retry' ? 3 : 2)
    expect(onError).not.toHaveBeenCalled()
    expect(result.current.isRecording).toBe(true)
    expect(nextTrack.stop).not.toHaveBeenCalled()
    await act(async () => { await result.current.stopRecording() })
  })

  it('preserves the next prewarmed stream when a canceled opening resolves late', async () => {
    let grantOld!: (stream: MediaStream) => void
    const oldTrack = { stop: vi.fn() }
    const oldStream = { getTracks: () => [oldTrack] } as unknown as MediaStream
    const nextTrack = { stop: vi.fn() }
    const nextStream = { getTracks: () => [nextTrack] } as unknown as MediaStream
    navigator.mediaDevices.getUserMedia = vi.fn()
      .mockImplementationOnce(() => new Promise<MediaStream>((resolve) => { grantOld = resolve }))
      .mockResolvedValue(nextStream)
    const source = vi.spyOn(FakeAudioContext.prototype, 'createMediaStreamSource')
    const { result } = renderHook(() => useVoiceRecorder({}))
    let warming: Promise<MediaStream | null> | undefined
    act(() => { warming = result.current.prewarm() })
    await act(async () => { result.current.cancelPrewarm(); await result.current.prewarm() })
    await act(async () => { grantOld(oldStream); await warming })
    await act(async () => { await result.current.startRecording() })
    expect(source).toHaveBeenCalledExactlyOnceWith(nextStream)
    expect(oldTrack.stop).toHaveBeenCalledTimes(1)
    expect(nextTrack.stop).not.toHaveBeenCalled()
    expect(result.current.isRecording).toBe(true)
    await act(async () => { await result.current.stopRecording() })
    source.mockRestore()
  })

  it('releases a stream granted after the turn already ended, instead of building a graph nobody is tracking', async () => {
    // The real failure this reproduces: startRecording() is async (it awaits
    // getUserMedia), so a short hold can reach stopRecording() while the mic
    // is still opening. stopRecording() then found every ref still null and
    // took its early return — and the pending getUserMedia resolved a beat
    // later and built a live audio graph with nothing left to stop it. The
    // OS recording indicator stayed lit over an app that believed it was
    // idle, and the orphaned recording then blocked every later press.
    const fakeTrack = { stop: vi.fn() }
    let grant: (s: MediaStream) => void = () => {}
    ;(navigator as any).mediaDevices.getUserMedia = vi.fn(
      () => new Promise<MediaStream>((resolve) => { grant = resolve }),
    )
    const createContext = vi.spyOn(FakeAudioContext.prototype, 'createMediaStreamSource')

    const { result } = renderHook(() => useVoiceRecorder({}))

    let starting: Promise<void> | undefined
    act(() => { starting = result.current.startRecording() })
    // The child lets go before the mic finished opening.
    await act(async () => { await result.current.stopRecording() })
    // ...and only now does the browser hand the microphone over.
    await act(async () => {
      grant({ getTracks: () => [fakeTrack] } as unknown as MediaStream)
      await starting
    })

    expect(createContext).not.toHaveBeenCalled()
    expect(fakeTrack.stop).toHaveBeenCalledTimes(1)
    expect(result.current.isRecording).toBe(false)
    createContext.mockRestore()
  })

  it('accepts the next press after a turn that was cancelled mid-open', async () => {
    // The consequence that actually reached a family: with the orphaned
    // recording above still counted as "recording", the guard at the top of
    // startRecording() rejected every subsequent press, so the mic button
    // silently did nothing for the rest of the session.
    const fakeTrack = { stop: vi.fn() }
    const fakeStream = { getTracks: () => [fakeTrack] } as unknown as MediaStream
    let grant: (s: MediaStream) => void = () => {}
    ;(navigator as any).mediaDevices.getUserMedia = vi.fn(
      () => new Promise<MediaStream>((resolve) => { grant = resolve }),
    )

    const onComplete = vi.fn()
    const { result } = renderHook(() => useVoiceRecorder({ onComplete }))

    let starting: Promise<void> | undefined
    act(() => { starting = result.current.startRecording() })
    await act(async () => { await result.current.stopRecording() })
    await act(async () => { grant(fakeStream); await starting })

    // A fresh press, with the microphone now available immediately. It has
    // to genuinely reopen the mic — the old guard let `isRecording` stay
    // true from the orphaned graph, which reads as "still recording" while
    // in fact refusing to record anything the child says from here on.
    const secondGetUserMedia = vi.fn(async () => fakeStream)
    ;(navigator as any).mediaDevices.getUserMedia = secondGetUserMedia
    await act(async () => { await result.current.startRecording() })
    expect(secondGetUserMedia).toHaveBeenCalledTimes(1)
    expect(result.current.isRecording).toBe(true)

    act(() => vi.advanceTimersByTime(500))
    await act(async () => { await result.current.stopRecording() })
    expect(onComplete).toHaveBeenCalledTimes(1)
  })

  it('accepts the next press after getUserMedia failed outright', async () => {
    // Same guard, different route in: a denied/unavailable mic must not
    // latch the button off either — the parent fixing the permission has to
    // be able to just press again.
    const fakeTrack = { stop: vi.fn() }
    const fakeStream = { getTracks: () => [fakeTrack] } as unknown as MediaStream
    ;(navigator as any).mediaDevices.getUserMedia = vi.fn(async () => {
      throw new DOMException('Denied', 'NotAllowedError')
    })

    const onError = vi.fn()
    const { result } = renderHook(() => useVoiceRecorder({ onError }))
    await act(async () => { await result.current.startRecording() })
    expect(onError).toHaveBeenLastCalledWith('permission-denied')

    ;(navigator as any).mediaDevices.getUserMedia = vi.fn(async () => fakeStream)
    await act(async () => { await result.current.startRecording() })
    expect(result.current.isRecording).toBe(true)
  })
})

describe('useVoiceRecorder level meter (trackLevel)', () => {
  // The meter is sampled once per animation frame. Drive those frames by
  // hand with a rising volume and count the hook's renders.
  async function recordWithFrames(trackLevel: boolean | undefined) {
    let frame: FrameRequestCallback | null = null
    ;(window as any).requestAnimationFrame = vi.fn((cb: FrameRequestCallback) => {
      frame = cb
      return 1
    })
    let volume = 0
    const originalCreate = FakeAudioContext.prototype.createAnalyser
    FakeAudioContext.prototype.createAnalyser = function () {
      const analyser = new FakeAnalyserNode()
      analyser.getByteFrequencyData = (arr: Uint8Array) => { arr.fill(volume) }
      return analyser
    }
    let renders = 0
    const { result } = renderHook(() => {
      renders += 1
      return useVoiceRecorder(trackLevel === undefined ? {} : { trackLevel })
    })
    await act(async () => {
      await result.current.startRecording()
    })
    const before = renders
    for (const v of [16, 32, 64, 96, 128]) {
      volume = v
      act(() => { (frame as FrameRequestCallback | null)?.(0) })
    }
    FakeAudioContext.prototype.createAnalyser = originalCreate
    return { result, framesRendered: renders - before }
  }

  it('keeps the level in a ref only when trackLevel is false, so frames cause no renders', async () => {
    const { result, framesRendered } = await recordWithFrames(false)
    expect(framesRendered).toBe(0)
    // The live value is still there for endpointing to read.
    expect(result.current.levelRef.current).toBe(1)
    expect(result.current.level).toBe(0)
  })

  it('still renders the meter by default, for the enrollment and verification screens', async () => {
    const { result, framesRendered } = await recordWithFrames(undefined)
    expect(framesRendered).toBeGreaterThanOrEqual(5)
    expect(result.current.level).toBe(1)
    expect(result.current.levelRef.current).toBe(1)
  })
})
