import { useState, useRef, useCallback, useEffect } from 'react'
import { logDebug } from './debugBus'
import { currentVoiceRate, VOICE_SPEED_CHANGE_EVENT } from './useVoiceSpeed'
import { createSpeechChunker, splitForSpeech } from '../utils/speechPieces'
import { audioSecondsOf, clearSpeechCache, governor, speechCache, speechCacheKey } from '../utils/speechCache'
import { useSessionStore } from '../store/sessionStore'
import { displayNameOf } from '../utils/displayName'
import { stopAllTones } from '../utils/toneEngine'

/**
 * Bede's spoken voice, and the only voice anything in this app speaks with:
 * the chat, Sound Time, Number Time and Map Practice (docs/DECISIONS.md
 * entry 46).
 *
 * Every line goes to the server's /tutor/speak. In installed Bede that is
 * Bede's own local voice (Kokoro, voice-service/) on the family's computer; cloud speech is never
 * used there. When no voice is set up, or Bede's voice is not answering
 * (asked once, then again after VOICE_RECHECK_MS), no line is requested at
 * all. When a line fails or times out, or the browser blocks playback, the
 * line is SILENT and everything on screen carries on. The browser's own
 * speechSynthesis is never used: it is not Bede's voice, and a child
 * hearing a different voice is worse than a line that is shown but not
 * spoken. (`bedesVoiceOnly.test.ts` fails if anything speaks through it.)
 * Nothing here touches a screen reader, which reads the page on its own
 * terms.
 */

// One <audio> element, reused for every turn's backend TTS playback rather
// than a fresh `new Audio()` per call — module-scoped so it survives hook
// remounts within the same tab, same as lastKnownTtsConfigured below.
// Confirmed on a Samsung Android tablet (Chrome): a brand-new media element
// created well after the page's initial unlock gesture can be silently
// refused by the browser's autoplay policy even though the page itself is
// otherwise "unlocked" — re-using the SAME element that was blessed by a
// real play() at login is the standard mitigation for that class of
// platform quirk (desktop Chrome and iOS Safari don't need it, but reusing
// one element costs nothing there either).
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
 * Call synchronously inside a real click/submit handler — e.g. the login
 * form's submit — BEFORE any await. Bede's very first line (the subject
 * opener) is spoken automatically once the session screen mounts, with no
 * user gesture directly in that call stack: it only exists because an
 * earlier async login/fetch chain finished. Strict browsers (iOS Safari
 * especially — this app's tablets are the primary target device) silently
 * refuse <audio>.play() unless it was unlocked
 * by a genuine, synchronous user gesture first. This "spends" that gesture
 * on a silent no-op so the later automatic speech isn't blocked.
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

// Once a real response confirms the backend has TTS configured, remember it
// for the rest of the tab session. A network-level exception in
// fetchPiece below (timeout, connection reset, a transient hiccup) says
// nothing about whether TTS is configured — it's a failure of that one call,
// not a fact about the deployment. Treating it as "unconfigured" was the
// actual cause of voice audibly flipping from the backend voice to the
// browser's robotic fallback partway through a session: one hiccupy request
// lied about the deployment being unconfigured even though every other call
// that session succeeded fine. Module-scoped (not a ref) since it should
// survive remounts of the hook within the same tab, same as resolvedVoice above.
let lastKnownTtsConfigured = false

/** How long one line may take to come back from /tutor/speak before it is
 *  given up and left silent. Applies to each piece of a line (below). */
export const SPEAK_REQUEST_TIMEOUT_MS = 20_000

export { FIRST_PIECE_MAX_CHARS, PIECE_MAX_CHARS, PREFETCH_AHEAD, splitForSpeech, createSpeechChunker } from '../utils/speechPieces'

/** A reply being spoken while it streams: see useTextToSpeech's
 *  openSpeechStream. */
export interface SpeechStream {
  push(text: string): void
  end(): void
}

// Whether Bede's voice can speak right now (GET /tutor/voice: a voice is set
// up and answering in this session's language). A "yes" is remembered for
// the sign-in. A "no" is remembered for VOICE_RECHECK_MS only, so a voice that
// comes back is picked up within a lesson, while an install with no voice
// still sends no line to /tutor/speak. A failed ASK is not remembered at
// all: it says nothing about the voice, so the next line asks again (and is
// silent meanwhile).
let voiceGate: { token: string; at: number; speaks: Promise<boolean> } | null = null

/** How long a "Bede's voice can't speak right now" answer is trusted. */
export const VOICE_RECHECK_MS = 60_000

/** Test seam: forget the remembered answer, and every kept line. */
export function resetVoiceGateForTests() { voiceGate = null; clearSpeechCache() }

async function askWhetherVoiceSpeaks(token: string): Promise<boolean> {
  try {
    const res = await fetch('/api/tutor/voice', { headers: { Authorization: `Bearer ${token}` } })
    if (!res.ok) throw new Error(`status ${res.status}`)
    const body = await res.json()
    return body?.configured === true && body?.available === true
  } catch (err) {
    if (voiceGate?.token === token) voiceGate = null
    logDebug(`TTS voice status unknown, staying silent for now: ${err instanceof Error ? err.message : String(err)}`)
    return false
  }
}

/** Whether Bede's voice can speak for this sign-in. Shared by the hook and
 *  the lesson screen, so both read one answer from one request. */
export function voiceSpeaks(token: string): Promise<boolean> {
  const now = Date.now()
  if (!voiceGate || voiceGate.token !== token) {
    voiceGate = { token, at: now, speaks: askWhetherVoiceSpeaks(token) }
    return voiceGate.speaks
  }
  const gate = voiceGate
  return gate.speaks.then((speaks) => {
    if (speaks || Date.now() - gate.at < VOICE_RECHECK_MS || voiceGate !== gate) return voiceGate?.speaks ?? speaks
    voiceGate = { token, at: Date.now(), speaks: askWhetherVoiceSpeaks(token) }
    return voiceGate.speaks
  })
}

/**
 * Drops the tool-card marker emoji (📖 🔍 ✨ 🌿 ⚠️) and *stage directions*
 * from a line before it is spoken.
 *
 * The markers are matched as whole characters (`u` flag, alternation). A
 * character class without `u` matched each emoji's two UTF-16 halves
 * separately, so any other emoji sharing a first half, such as 😊, lost it
 * and reached the voice as a lone, unreadable surrogate.
 */
export function stripSpokenMarkers(text: string): string {
  return text.replace(/(?:📖|🔍|✨|🌿|⚠\uFE0F?)\s*/gu, '').replace(/\*[^*]+\*/g, '')
}

/** The /tutor/speak body for one piece. When the learner's plan says how the
 *  voice should say their name (`name_pronunciation`, "mah-TAY-oh"), the name
 *  Bede calls them and that respelling go with the line, so the local voice
 *  says it the family's way. Nothing else about the learner is sent. */
export function speakRequestBody(
  text: string,
  config: { student_name?: string | null; preferred_name?: string | null; name_pronunciation?: string | null } | null | undefined,
): { text: string; name?: string; name_pronunciation?: string } {
  const say = config?.name_pronunciation?.trim()
  const name = displayNameOf(config)
  return say && name ? { text, name, name_pronunciation: say } : { text }
}

export function useTextToSpeech(token: string | null = null, initialEnabled: boolean = true) {
  const [isSpeaking, setIsSpeaking] = useState(false)
  const [enabled, setEnabled] = useState(initialEnabled)
  const speakingRef = useRef(false)
  const audioRef = useRef<HTMLAudioElement | null>(null)
  // This instance's identity for audibleOwner.
  const ownerRef = useRef<object>({})
  const stoppedRef = useRef(false)
  // Bumped by stop() only (never by speak() — a second queued item within
  // the same still-active turn must NOT invalidate an earlier one still
  // mid-flight; see piecesRef below). Each pump() pass captures the
  // current value once and threads it through as myGeneration. Without
  // this, a slow /api/tutor/speak response from an OLD turn could resolve
  // AFTER a NEWER turn's own stop()-then-speak() sequence had already
  // reset stoppedRef back to false, sail past that check, and start
  // playing on top of (and clobbering audioRef for) the new turn's own
  // audio — two Bedes talking at once. This is the actual bug a plain
  // boolean can't catch: stoppedRef only remembers "was stop() the LAST
  // thing that happened," not "is this SPECIFIC in-flight call still the
  // one that should be allowed to play."
  const generationRef = useRef(0)

  // Every /tutor/speak request still in flight, so stop() can drop them all
  // (a barge-in must not leave the next pieces of a reply being fetched).
  const inFlightRef = useRef(new Set<AbortController>())

  /** Fetches one piece of a line from /tutor/speak. `blob` is null when the
   *  request failed, timed out, was dropped by stop(), or the server had no
   *  audio for it (204). `configured` is the X-TTS-Configured header. */
  const fetchPiece = useCallback(async (text: string, gen: number, index: number): Promise<{ blob: Blob | null; configured: boolean }> => {
    if (!token) return { blob: null, configured: false }
    const asked = performance.now()
    // Timing only, never the words (docs/VOICE_SETUP.md, "Reading the voice
    // timing lines"): which piece, how long it is, how long it took, how big.
    const timing = (outcome: string, bytes = 0) => logDebug(
      `TTS piece fetched gen=${gen} idx=${index} chars=${text.length} ms=${Math.round(performance.now() - asked)} bytes=${bytes} ${outcome}`)
    // A provider that never answers must not leave Bede "speaking" forever:
    // isSpeaking holds the mic back in continuous voice mode. The piece is
    // given up and stays silent; the lesson goes on.
    const body = JSON.stringify(speakRequestBody(text, useSessionStore.getState().sessionConfig))
    // A line already spoken this sign-in, at this speed, is in memory: say it
    // again without asking the server (utils/speechCache.ts).
    const key = speechCacheKey(token, currentVoiceRate(), body)
    const kept = speechCache.get(key)
    if (kept) {
      timing('cached', kept.size)
      return { blob: kept, configured: true }
    }
    const controller = new AbortController()
    inFlightRef.current.add(controller)
    let timedOut = false
    const timer = setTimeout(() => { timedOut = true; controller.abort() }, SPEAK_REQUEST_TIMEOUT_MS)
    try {
      const res = await fetch('/api/tutor/speak', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
        body,
        signal: controller.signal,
      })
      const configured = res.headers.get('X-TTS-Configured') === 'True'
      lastKnownTtsConfigured = configured
      if (res.status !== 200) { // 204 = synthesis unavailable
        timing(`status=${res.status}`)
        // A silent answer after a long wait is the voice falling behind.
        governor.record(performance.now() - asked, false)
        return { blob: null, configured }
      }
      const blob = await res.blob()
      timing('ok', blob.size)
      governor.record(performance.now() - asked, true, audioSecondsOf(blob))
      speechCache.set(key, blob)
      return { blob, configured }
    } catch (err) {
      timing(controller.signal.aborted ? (timedOut ? 'timeout' : 'dropped') : `failed=${err instanceof Error ? err.name : 'error'}`)
      // A piece the learner's own stop() dropped says nothing about the voice.
      if (timedOut || !controller.signal.aborted) governor.record(performance.now() - asked, false)
      return { blob: null, configured: lastKnownTtsConfigured }
    } finally {
      clearTimeout(timer)
      inFlightRef.current.delete(controller)
    }
  }, [token])

  /** Plays one fetched piece on the shared element, at the child's chosen
   *  speed, and resolves when it ends (or fails, or stop() interrupts it).
   *  Returns whether audio actually started: a refused play() is reported
   *  as not spoken, never assumed. */
  const playPiece = useCallback(async (blob: Blob, myGeneration: number, index: number, ahead: number): Promise<boolean> => {
    // A newer stop() has superseded this line while it was being fetched —
    // see generationRef's own comment for why stoppedRef alone can't catch
    // this. Nothing between here and audio.play() below awaits anything, so
    // one check here is sufficient.
    if (stoppedRef.current || generationRef.current !== myGeneration) return false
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
          if (stoppedRef.current || generationRef.current !== myGeneration) { audio.pause(); return }
          played = true
          // The gap is the silence between the end of the last piece and
          // the start of this one, which is what a child hears as a stutter.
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
  // streaming (openSpeechStream) both feed this one queue, so pieces play
  // back to back whichever way they arrived. `result` is the piece's
  // /tutor/speak request once it has been started.
  type Piece = { text: string; gen: number; index: number; result?: Promise<{ blob: Blob | null; configured: boolean }> }
  const piecesRef = useRef<Piece[]>([])
  // Numbers the pieces of one generation, for the timing lines only.
  const pieceIndexRef = useRef(0)
  // When the last piece of this generation finished playing, for the gap.
  const lastEndedRef = useRef<{ gen: number; at: number } | null>(null)
  // True while a piece is playing (the piece is no longer in piecesRef). Only
  // then are the NEXT pieces fetched ahead, at most PREFETCH_AHEAD of them:
  // the first piece of a line is asked for alone, so the first sound waits on
  // one short request, and two ahead (not one) covers a slow connection
  // where one piece takes longer to arrive than the last one took to play.
  const playingRef = useRef(false)
  // Streams still open in the current generation: Bede is "speaking" until
  // each has ended and every piece it queued has played.
  const openStreamsRef = useRef(new Set<object>())

  /** Starts a piece's request, once, after asking whether Bede's voice can
   *  speak at all (no voice, or one switched off: nothing is requested). */
  const startFetch = useCallback((piece: Piece) => {
    if (piece.result) return
    piece.result = (async () => {
      if (!token || !(await voiceSpeaks(token))) {
        logDebug('TTS voice not available on this deployment: line shown, not spoken')
        return { blob: null, configured: lastKnownTtsConfigured }
      }
      if (generationRef.current !== piece.gen) return { blob: null, configured: lastKnownTtsConfigured }
      return fetchPiece(piece.text, piece.gen, piece.index)
    })()
  }, [fetchPiece, token])

  /** Starts the requests for the pieces after the one playing, never more
   *  than PREFETCH_AHEAD of them (fewer while the voice is slow:
   *  utils/speechCache.ts's governor). Returns how many are fetched or waiting. */
  const prefetchAhead = useCallback(() => {
    const ahead = piecesRef.current.slice(0, governor.ahead())
    for (const piece of ahead) startFetch(piece)
    return ahead.length
  }, [startFetch])

  // True while a pump() pass owns the queue (one at a time per generation).
  const pumpingRef = useRef(false)

  /** Bede has stopped speaking once nothing is queued, playing, or still
   *  streaming in this generation. */
  const settleIfIdle = useCallback(() => {
    if (!pumpingRef.current && piecesRef.current.length === 0 && openStreamsRef.current.size === 0) {
      speakingRef.current = false
      setIsSpeaking(false)
    }
  }, [])

  /** Plays the queued pieces in order: each requested, the next fetched while
   *  the current one plays, and played back to back. A piece that fails is
   *  skipped silently and the rest goes on. stop() ends it all. */
  const pump = useCallback(async () => {
    if (pumpingRef.current) return
    pumpingRef.current = true
    const myGeneration = generationRef.current
    const live = () => !stoppedRef.current && generationRef.current === myGeneration
    let spokeAny = false
    let configured = lastKnownTtsConfigured
    while (live() && piecesRef.current.length > 0) {
      const piece = piecesRef.current[0]
      startFetch(piece)
      const fetched = await piece.result!
      configured = fetched.configured
      if (!live()) break
      piecesRef.current.shift()
      // Prefetch: ask for the next pieces before this one starts playing.
      const ahead = prefetchAhead()
      logDebug(`TTS piece gen=${myGeneration} queued=${piecesRef.current.length} ${fetched.blob ? 'playing' : 'silent'} chars=${piece.text.length}`)
      playingRef.current = true
      if (fetched.blob && await playPiece(fetched.blob, myGeneration, piece.index, ahead)) spokeAny = true
      if (generationRef.current === myGeneration) playingRef.current = false
    }
    // A stop() while this pass was in flight bumped the generation and reset
    // the state itself; any newer pass manages its own, so a superseded pass
    // has nothing left to clean up.
    if (generationRef.current === myGeneration) {
      pumpingRef.current = false
      // A line that did not play stays silent. Bede never switches to the
      // browser's own voice, whatever the reason: no voice configured, a
      // failed line, or a browser that blocked playback (armAutoReUnlock
      // self-heals that on the next real tap).
      if (!spokeAny) logDebug(`TTS line not spoken, staying silent: configured=${configured}`)
      settleIfIdle()
    }
  }, [playPiece, prefetchAhead, settleIfIdle, startFetch])

  /** Queues pieces in the generation they belong to (a piece from an older
   *  generation, after a stop(), is dropped) and keeps the queue moving. */
  const enqueue = useCallback((texts: string[], gen: number) => {
    if (gen !== generationRef.current) return
    const clean = texts.map((t) => stripSpokenMarkers(t).replace(/\s+/g, ' ').trim()).filter(Boolean)
    if (clean.length === 0) return
    for (const text of clean) piecesRef.current.push({ text, gen, index: pieceIndexRef.current++ })
    speakingRef.current = true
    setIsSpeaking(true)
    // A piece arriving while another plays is one of the next: fetch it now.
    if (playingRef.current) prefetchAhead()
    pump()
  }, [prefetchAhead, pump])

  const speak = useCallback((text: string) => {
    if (!enabled || !text.trim()) return
    stoppedRef.current = false
    // Strip tool-result prefixes (📖, 🔍, ✨, 🌿) for natural speech. No `^`
    // anchor: a marker emoji can appear mid-string, not just at position 0.
    const cleanText = stripSpokenMarkers(text.trim())
    // The first thing to check for any "Bede said it twice" report: if this
    // line appears twice for one turn, the duplication is upstream in
    // consumeTurnStream, not in playback below.
    logDebug(`TTS speak() queued depth=${piecesRef.current.length} gen=${generationRef.current} speaking=${speakingRef.current} chars=${cleanText.length}`)
    enqueue(splitForSpeech(cleanText), generationRef.current)
  }, [enabled, enqueue])

  /**
   * Speaks a reply WHILE it streams (createSpeechChunker): push() each chunk
   * of text as it arrives and end() when the reply is done. The first sound
   * comes after the reply's first clause, not its last word. The stream
   * belongs to the generation it was opened in: a stop() (a barge-in, a new
   * turn, muting) ends it, and anything pushed after that is dropped, so one
   * turn's speech never mixes with the next turn's. With speech switched off
   * it is a stream that says nothing.
   */
  const openSpeechStream = useCallback((): SpeechStream => {
    if (!enabled) return { push: () => {}, end: () => {} }
    stoppedRef.current = false
    const gen = generationRef.current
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
  }, [enabled, enqueue, settleIfIdle])

  const stop = useCallback(() => {
    logDebug(`TTS stop() gen=${generationRef.current}->${generationRef.current + 1} wasSpeaking=${speakingRef.current} queued=${piecesRef.current.length}`)
    stoppedRef.current = true
    generationRef.current += 1
    piecesRef.current = []
    pieceIndexRef.current = 0
    lastEndedRef.current = null
    openStreamsRef.current.clear()
    pumpingRef.current = false
    playingRef.current = false
    speakingRef.current = false
    setIsSpeaking(false)
    // Drop the pieces of this line still being fetched.
    for (const controller of inFlightRef.current) controller.abort()
    inFlightRef.current.clear()
    // The element itself, not only what this hook believes is playing:
    // see silenceSharedAudio.
    silenceSharedAudio()
    audioRef.current = null
    // The generated tones of Ear Training end on the same paths Bede's voice
    // does: a pause, a mute, a break, a new turn (utils/toneEngine.ts).
    stopAllTones()
  }, [])

  const toggle = useCallback(() => {
    if (enabled) stop()
    setEnabled((v) => !v)
  }, [enabled, stop])

  // A speed chosen while Bede is speaking applies to the line already
  // playing, not only the next one.
  useEffect(() => {
    const onSpeedChange = () => { if (audioRef.current) applyVoiceRate(audioRef.current) }
    window.addEventListener(VOICE_SPEED_CHANGE_EVENT, onSpeedChange)
    return () => window.removeEventListener(VOICE_SPEED_CHANGE_EVENT, onSpeedChange)
  }, [])

  // Cleans up on unmount too, not just when a caller explicitly calls
  // stop() — navigating away from a screen that's mid-speech (e.g. this
  // component unmounting because the app switched views) must not leave
  // its audio playing in the background indefinitely, which the original
  // version only did for the old browser-voice path, never for the
  // backend-audio path (audioRef).
  useEffect(() => {
    const inFlight = inFlightRef.current
    const owner = ownerRef.current
    return () => {
      generationRef.current += 1
      piecesRef.current = []
      // Nothing keeps downloading for a screen that is gone.
      for (const controller of inFlight) controller.abort()
      inFlight.clear()
      // Only this screen's own audio: another screen may be speaking.
      if (audibleOwner === owner) silenceSharedAudio()
      audioRef.current = null
    }
  }, [])

  // Bede's voice is the server's, so every browser that can play audio supports it.
  return { speak, openSpeechStream, stop, toggle, isSpeaking, enabled, isSupported: true }
}
