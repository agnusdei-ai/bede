import { useState, useRef, useCallback, useEffect } from 'react'
import { speakViaBackend } from './api'
import { PREFETCH_AHEAD, createSpeechChunker, splitForSpeech } from './speechPieces'
import { logDebug } from './debugBus'
import { currentVoiceRate, VOICE_SPEED_CHANGE_EVENT } from './useVoiceSpeed'

// Bede's spoken voice in the demo, and the only voice the demo speaks with:
// the chat and Number Time (docs/DECISIONS.md, the beta voice decision).
// Every line goes to the server's /tutor/speak. When a line fails, times
// out, or the browser blocks playback, the line is SILENT and the visitor
// carries on reading: the browser's own speechSynthesis is never used, since
// it is not Bede's voice. Nothing here touches a screen reader.

// One <audio> element, reused for every turn's backend TTS playback rather
// than a fresh `new Audio()` per call — module-scoped so it survives hook
// remounts within the same tab. Confirmed on a Samsung Android tablet
// (Chrome): a brand-new media element created well after the page's initial
// unlock gesture can be silently refused by the browser's autoplay policy
// even though the page itself is otherwise "unlocked" — re-using the SAME
// element that was blessed by a real play() at login is the standard
// mitigation for that class of platform quirk (desktop Chrome and iOS
// Safari don't need it, but reusing one element costs nothing there either).
// Short preview of a line for the debug overlay's ring buffer — enough to
// tell two utterances apart, or to spot the SAME one spoken twice, without
// flooding the buffer. Bede's own generated speech, never the child's input.
function ttsPreview(text: string): string {
  const flat = text.replace(/\s+/g, ' ').trim()
  return flat.length > 42 ? `${flat.slice(0, 42)}…` : flat
}

let sharedAudioEl: HTMLAudioElement | null = null
function getSharedAudioElement(): HTMLAudioElement {
  if (!sharedAudioEl) {
    sharedAudioEl = new Audio()
    guardSharedElement(sharedAudioEl)
  }
  return sharedAudioEl
}

// Barge-in is a hard guarantee, not a best effort (owner's iPhone test,
// 2026-12-02): a reply kept playing for 35 seconds through six mic presses,
// each of which called stop(). Its 'ended' handler was still attached when
// it finally finished, so stop() had never found it: the hook had already
// counted that piece as finished (isSpeaking was false) while the element
// went on playing. Whatever ends a piece's wait early, the element itself is
// the source of truth, so stopping now works on the ELEMENT, never only on
// what the hook believes is playing:
//   - silenceSharedAudio() pauses the one shared element unconditionally,
//     ends the wait of whichever piece was playing, and detaches its
//     handlers;
//   - audibleUrl is the one source allowed to be heard. A 'play' or
//     'playing' event for anything else (a play() that resolves after the
//     pause, a platform resuming the element after an audio-session
//     interruption) is paused at once. The silent unlock clip is allowed.
let audibleUrl: string | null = null
let finishPlaying: (() => void) | null = null
// Which hook instance started what is playing: leaving a screen silences
// only its own audio.
let audibleOwner: object | null = null

function guardSharedElement(el: HTMLAudioElement) {
  const enforce = () => {
    const src = el.getAttribute('src') ?? ''
    if (src === SILENT_WAV_DATA_URI || (audibleUrl !== null && src === audibleUrl)) return
    logDebug('TTS superseded audio tried to play: paused')
    el.pause()
  }
  el.addEventListener('play', enforce)
  el.addEventListener('playing', enforce)
}

/** Silences the shared element whatever the hook believes is playing. */
function silenceSharedAudio() {
  audibleUrl = null
  audibleOwner = null
  const finish = finishPlaying
  finishPlaying = null
  const el = sharedAudioEl
  if (el) {
    // Paused when it is playing or asked to play (paused is false from the
    // moment play() is called), or when a piece is still waiting on it.
    if (!el.paused || finish) el.pause()
    el.onended = null
    el.onerror = null
  }
  // pause() never fires 'ended': the piece still waiting on it is released
  // here, the same way a natural end would release it.
  finish?.()
}

/**
 * Plays Bede's line at the child's chosen speed (useVoiceSpeed.ts: Slow 0.5,
 * Normal 1, Faster 1.5) with the pitch kept, so Bede still sounds like Bede.
 * It scales playback only: the voice's own base pace is set on the server
 * and is not changed here.
 *
 * Call it AFTER setting `src`: loading a new source resets playbackRate to
 * defaultPlaybackRate, so both are set, and pitch preservation is set every
 * time rather than trusted to have stuck. `webkitPreservesPitch` is the
 * older Safari name for the same switch.
 */
export function applyVoiceRate(audio: HTMLAudioElement, rate: number = currentVoiceRate()) {
  const el = audio as HTMLAudioElement & { webkitPreservesPitch?: boolean }
  el.preservesPitch = true
  el.webkitPreservesPitch = true
  el.defaultPlaybackRate = rate
  el.playbackRate = rate
}

const SILENT_WAV_DATA_URI = 'data:audio/wav;base64,UklGRiQAAABXQVZFZm10IBAAAAABAAEARKwAAIhYAQACABAAZGF0YQAAAAA='

// Real report: the login-time unlockSpeechForSession() call below is
// supposed to permanently bless sharedAudioEl for the rest of the tab
// (once ANY play() succeeds on an element, later programmatic play()
// calls on that SAME element are allowed indefinitely, gesture or not —
// the whole reason a shared singleton element exists at all). In
// practice a family reported audio.play() being rejected as
// autoplay-blocked on EVERY subsequent turn, not just an occasional one —
// meaning the initial unlock itself wasn't taking, or wasn't durable,
// on their device/browser. Rather than staying permanently blocked for
// the rest of the session once that happens, arm a one-shot retry that
// re-primes the same element on the very next genuine user gesture
// anywhere on the page (a subject switch, a mic tap, anything) — cheap
// and self-healing, instead of requiring a full reload to recover.
let reUnlockArmed = false
function armAutoReUnlock() {
  if (reUnlockArmed) return
  reUnlockArmed = true
  const retry = () => {
    document.removeEventListener('pointerdown', retry, true)
    reUnlockArmed = false
    try {
      const audio = getSharedAudioElement()
      const wasPlaying = !audio.paused
      if (wasPlaying) return // don't stomp audio that's actually mid-playback right now
      audio.src = SILENT_WAV_DATA_URI
      audio.volume = 0
      audio.play().then(() => { audio.pause(); audio.volume = 1.0 }).catch(() => { audio.volume = 1.0 })
    } catch {
      // best-effort — this is a background recovery attempt, never worth surfacing
    }
  }
  document.addEventListener('pointerdown', retry, true)
}

/**
 * Call synchronously inside a real click handler — e.g. the "Generate my
 * code" button — BEFORE any await. Bede's
 * very first line (the subject opener) is spoken automatically once the
 * chat screen mounts, with no user gesture directly in that call stack: it
 * only exists because an earlier async fetch/stream finished. Strict
 * browsers (iOS Safari especially, and this app's primary target is
 * tablets) silently refuse both speechSynthesis and <audio>.play() unless
 * they were unlocked by a genuine, synchronous user gesture first. This
 * "spends" that gesture on a silent no-op so the later automatic speech
 * isn't blocked.
 */
export function unlockSpeechForSession() {
  try {
    const audio = getSharedAudioElement()
    audio.src = SILENT_WAV_DATA_URI
    audio.volume = 0
    audio.play().then(() => { audio.pause(); audio.volume = 1.0 }).catch(() => { audio.volume = 1.0 })
  } catch {
    // best-effort
  }
}

/**
 * Drop the tool-card marker emoji and *stage directions* before a line is
 * spoken. The markers are alternatives, not a character class, and the regex
 * carries the `u` flag: without it a class like `[📖🔍]` is a set of UTF-16
 * halves, so it also matched half of any other emoji (😊) and sent a lone
 * surrogate to the voice. Mirrors the app's helper of the same name;
 * `useTextToSpeech.markers.test.ts` asserts the two agree.
 */
export function stripSpokenMarkers(text: string): string {
  return text.replace(/(?:📖|🔍|✨|🌿|⚠\uFE0F?)\s*/gu, '').replace(/\*[^*]+\*/g, '')
}

/** A reply being spoken while it streams: see openSpeechStream. */
export interface SpeechStream {
  push(text: string): void
  end(): void
}

export function useTextToSpeech(speakToken: string | null = null) {
  const [isSpeaking, setIsSpeaking] = useState(false)
  const audioRef = useRef<HTMLAudioElement | null>(null)
  // This instance's identity for audibleOwner.
  const ownerRef = useRef<object>({})
  // Unlike homeschool-tutor's version of this hook, every speak() (and
  // every openSpeechStream()) here is a fresh, standalone utterance that
  // fully supersedes whatever came before it. So this is bumped on EVERY
  // speak() call, not just stop(): the moment a new
  // speak() starts, any earlier call's still-in-flight backend request
  // must never be allowed to start playing once it finally resolves —
  // without this, a slow response from an OLD turn could land after a
  // NEWER turn's own speak() had already started, and since nothing else
  // here tracked that, it would just play on top of it — two Bedes
  // talking at once.
  const generationRef = useRef(0)
  // Aborted by stop() and by a new speak(): drops the pieces of the line
  // being replaced that are still being fetched.
  const fetchesRef = useRef<AbortController | null>(null)

  /** Plays one fetched piece on the shared element and resolves when it
   *  ends (or fails, or stop() interrupts it). Whether audio started. */
  const playPiece = useCallback(async (blob: Blob, myGeneration: number, index: number, ahead: number): Promise<boolean> => {
    // A newer speak() or stop() has superseded this call while we were
    // waiting on the network — see generationRef's own comment.
    if (generationRef.current !== myGeneration) return false
    const url = URL.createObjectURL(blob)
    const audio = getSharedAudioElement()
    audioRef.current = audio
    let played = false
    await new Promise<void>((resolve) => {
      let done = false
      const finish = () => {
        if (done) return
        done = true
        if (finishPlaying === finish) finishPlaying = null
        resolve()
      }
      finishPlaying = finish
      audibleOwner = ownerRef.current
      audio.onended = () => {
        logDebug(`TTS backend playback ENDED gen=${myGeneration}`)
        if (generationRef.current === myGeneration) lastEndedRef.current = { gen: myGeneration, at: performance.now() }
        finish()
      }
      audio.onerror = () => {
        // An 'error' event with no error on the element belongs to the source
        // this one replaced: the piece playing now is fine, so its wait goes on.
        if (!audio.error) return
        logDebug(`TTS backend playback ERROR gen=${myGeneration}`)
        finish()
      }
      // Every piece, not only the first: loading a new source resets the rate.
      audibleUrl = url
      audio.src = url
      applyVoiceRate(audio)
      audio.play()
        // Two STARTs without an ENDED between them means two clips are
        // overlapping on the shared element — that is what a doubled or
        // "reverby" Bede sounds like.
        .then(() => {
          // stop() came while play() was starting: it must not be heard.
          if (generationRef.current !== myGeneration) { audio.pause(); return }
          played = true
          // The gap is the silence between the end of the last piece and
          // the start of this one, which is what a visitor hears as a stutter.
          const last = lastEndedRef.current
          const gap = last && last.gen === myGeneration ? `${Math.round(performance.now() - last.at)}` : 'first'
          logDebug(`TTS backend playback STARTED gen=${myGeneration} idx=${index} gap_ms=${gap} ahead=${ahead}`)
        })
        .catch((err) => {
          // autoplay-blocked or decode error — playback never started.
          // Arm a self-healing retry for the next real tap rather than
          // staying silently blocked for the rest of the session — see
          // armAutoReUnlock's own comment.
          logDebug(`backend TTS audio.play() rejected: ${err instanceof Error ? err.message : String(err)}`)
          armAutoReUnlock()
          // A refused play() whose element is playing anyway is still this
          // piece: its wait ends with the audio, not before it.
          if (audio.paused) finish()
        })
    })
    URL.revokeObjectURL(url)
    if (generationRef.current === myGeneration) audioRef.current = null
    return played
  }, [])

  // The pieces waiting to be spoken, in order, each tagged with the
  // generation it was queued in. A whole line (speak) and a reply still
  // streaming (openSpeechStream) both feed this one queue, exactly as in the
  // app's hook. `result` is the piece's /tutor/speak request once started.
  type Piece = { text: string; gen: number; index: number; result?: Promise<{ audio: Blob | null; configured: boolean }> }
  const piecesRef = useRef<Piece[]>([])
  // Numbers the pieces of one generation, for the timing lines only.
  const pieceIndexRef = useRef(0)
  // When the last piece of this generation finished playing, for the gap.
  const lastEndedRef = useRef<{ gen: number; at: number } | null>(null)
  // True while a piece plays: only then are the NEXT pieces fetched ahead, at
  // most PREFETCH_AHEAD of them, so the first piece of a line is asked for
  // alone and a slow connection still has a piece ready when one ends.
  const playingRef = useRef(false)
  const pumpingRef = useRef(false)
  // Streams still open in this generation: Bede is "speaking" until each has
  // ended and every piece it queued has played.
  const openStreamsRef = useRef(new Set<object>())

  const startFetch = useCallback((piece: Piece) => {
    if (piece.result) return
    if (!speakToken || generationRef.current !== piece.gen || !fetchesRef.current) {
      piece.result = Promise.resolve({ audio: null, configured: false })
      return
    }
    const asked = performance.now()
    const signal = fetchesRef.current.signal
    piece.result = speakViaBackend(speakToken, piece.text, signal).then((r) => {
      // Timing only, never the words (docs/VOICE_SETUP.md, "Reading the voice
      // timing lines"): which piece, how long it is, how long it took, how big.
      const outcome = r.audio ? 'ok' : signal.aborted ? 'dropped' : 'no-audio'
      logDebug(`TTS piece fetched gen=${piece.gen} idx=${piece.index} chars=${piece.text.length} `
        + `ms=${Math.round(performance.now() - asked)} bytes=${r.audio?.size ?? 0} ${outcome}`)
      return r
    })
  }, [speakToken])

  /** Starts the requests for the pieces after the one playing, never more
   *  than PREFETCH_AHEAD of them. Returns how many are fetched or waiting. */
  const prefetchAhead = useCallback(() => {
    const ahead = piecesRef.current.slice(0, PREFETCH_AHEAD)
    for (const piece of ahead) startFetch(piece)
    return ahead.length
  }, [startFetch])

  const settleIfIdle = useCallback(() => {
    if (!pumpingRef.current && piecesRef.current.length === 0 && openStreamsRef.current.size === 0) setIsSpeaking(false)
  }, [])

  /** Plays the queued pieces in order: each requested, the next fetched
   *  while the current one plays, a failed piece skipped. A newer speak() or
   *  stop() ends it and drops the pieces still being fetched. */
  const pump = useCallback(async () => {
    if (pumpingRef.current) return
    pumpingRef.current = true
    const myGeneration = generationRef.current
    let spoke = false
    let configured = false
    let fetchedAudio = false
    while (generationRef.current === myGeneration && piecesRef.current.length > 0) {
      const piece = piecesRef.current[0]
      startFetch(piece)
      const { audio: blob, configured: c } = await piece.result!
      configured = c
      if (generationRef.current !== myGeneration) break
      piecesRef.current.shift()
      // Prefetch: ask for the next pieces before this one starts playing.
      const ahead = prefetchAhead()
      if (!blob) continue
      fetchedAudio = true
      playingRef.current = true
      if (await playPiece(blob, myGeneration, piece.index, ahead)) spoke = true
      if (generationRef.current === myGeneration) playingRef.current = false
    }
    if (generationRef.current === myGeneration) {
      pumpingRef.current = false
      // A line that did not play stays silent, whatever the reason: no voice
      // configured, a failed or timed-out line, or a browser that blocked
      // playback (armAutoReUnlock self-heals that on the next real tap).
      // Bede never switches to the browser's own voice.
      if (!spoke) logDebug(`TTS line not spoken, staying silent: configured=${configured} fetchedAudio=${fetchedAudio}`)
      settleIfIdle()
    }
  }, [playPiece, prefetchAhead, settleIfIdle, startFetch])

  const enqueue = useCallback((texts: string[], gen: number) => {
    if (gen !== generationRef.current) return
    const clean = texts.map((t) => stripSpokenMarkers(t).replace(/\s+/g, ' ').trim()).filter(Boolean)
    if (clean.length === 0) return
    for (const text of clean) piecesRef.current.push({ text, gen, index: pieceIndexRef.current++ })
    setIsSpeaking(true)
    if (playingRef.current) prefetchAhead()
    pump()
  }, [prefetchAhead, pump])

  /** Starts a new generation: everything earlier is superseded and its
   *  pieces still being fetched are dropped. */
  const newGeneration = useCallback(() => {
    generationRef.current += 1
    fetchesRef.current?.abort()
    fetchesRef.current = new AbortController()
    piecesRef.current = []
    pieceIndexRef.current = 0
    lastEndedRef.current = null
    openStreamsRef.current.clear()
    pumpingRef.current = false
    playingRef.current = false
    // The element itself, not only what this hook believes is playing:
    // see silenceSharedAudio.
    silenceSharedAudio()
    audioRef.current = null
    return generationRef.current
  }, [])

  const stop = useCallback(() => {
    newGeneration()
    fetchesRef.current?.abort()
    fetchesRef.current = null
    logDebug(`TTS stop() gen=${generationRef.current}`)
    setIsSpeaking(false)
  }, [newGeneration])

  const speak = useCallback(async (text: string) => {
    // No `^` anchor: a marker emoji can appear mid-string, not just at
    // position 0.
    const clean = stripSpokenMarkers(text).trim()
    if (!clean) return
    // Every speak() is a fresh line that supersedes whatever came before it.
    const myGeneration = newGeneration()
    // First thing to check for any "Bede said it twice" report: this line
    // appearing twice for one turn means the duplication is upstream in the
    // turn-stream consumer, not in playback below.
    logDebug(`TTS speak() gen=${myGeneration} text="${ttsPreview(clean)}"`)
    enqueue(splitForSpeech(clean), myGeneration)
  }, [enqueue, newGeneration])

  /**
   * Speaks a reply WHILE it streams, exactly as the app's hook does
   * (createSpeechChunker): push() each chunk of text as it arrives, end()
   * when the reply is done. Opening a stream supersedes whatever was being
   * said, as speak() does; a later stop() or speak() ends the stream, and
   * anything pushed after that is dropped, so one turn's speech never mixes
   * with the next turn's.
   */
  const openSpeechStream = useCallback((): SpeechStream => {
    const gen = newGeneration()
    const chunker = createSpeechChunker()
    const handle = {}
    openStreamsRef.current.add(handle)
    let open = true
    logDebug(`TTS stream opened gen=${gen}`)
    return {
      push: (text: string) => {
        if (!open || gen !== generationRef.current) return
        enqueue(chunker.push(text), gen)
      },
      end: () => {
        if (!open) return
        open = false
        if (gen !== generationRef.current) return
        openStreamsRef.current.delete(handle)
        enqueue(chunker.end(), gen)
        settleIfIdle()
      },
    }
  }, [enqueue, newGeneration, settleIfIdle])

  // A speed chosen while Bede is speaking applies to the line already
  // playing, not only the next one.
  useEffect(() => {
    const onSpeedChange = () => { if (audioRef.current) applyVoiceRate(audioRef.current) }
    window.addEventListener(VOICE_SPEED_CHANGE_EVENT, onSpeedChange)
    return () => window.removeEventListener(VOICE_SPEED_CHANGE_EVENT, onSpeedChange)
  }, [])

  // Unmount cleanup — a screen switch (e.g. main chat -> Mastery preview)
  // unmounts this hook's owning component; without this, any audio that
  // was still playing at that moment keeps playing in the background with
  // nothing left able to stop it, since stop() is a function on an
  // instance that no longer exists once unmounted.
  useEffect(() => {
    const owner = ownerRef.current
    return () => {
      generationRef.current += 1
      piecesRef.current = []
      // Nothing keeps downloading for a screen that is gone.
      fetchesRef.current?.abort()
      fetchesRef.current = null
      // Only this screen's own audio: another screen may be speaking.
      if (audibleOwner === owner) silenceSharedAudio()
      audioRef.current = null
    }
  }, [])

  return { speak, openSpeechStream, stop, isSpeaking }
}
