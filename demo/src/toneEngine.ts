import { restorePlaybackAudioSession } from './audioSession'

/**
 * The tone engine: short pure tones the browser makes itself with Web Audio,
 * for Ear Training (owner direction 2026-12-11). No audio file, no network,
 * no model, nothing recorded, and never the microphone.
 *
 * It is not Bede's voice and never imitates it. Bede speaks only through
 * useTextToSpeech (bedesVoiceOnly.test.ts); this file is the one other place
 * allowed to touch AudioContext and OscillatorNode, and that test fails if
 * any other shipped file does.
 *
 * Safety, all tested against a fake AudioContext:
 *  - a tone starts only soon after a real tap, key press or touch
 *    (`GESTURE_WINDOW_MS`); nothing plays on load or from a timer;
 *  - one shared AudioContext, resumed from that gesture (iOS and Safari);
 *  - a hard volume ceiling (`MAX_GAIN`), a short fade in and out on every
 *    tone so there is no click, and a clamped pitch range and length;
 *  - it never plays while Bede is speaking, and it stops Bede first;
 *  - `stopAllTones()` is called from the same stop path Bede's voice uses
 *    (pause, mute, break, a new turn), when a screen closes, and when the page
 *    is hidden.
 *
 * demo/src/toneEngine.ts is this file byte for byte (demo/src/toneParity.test.ts).
 */

/** The loudest any tone may ever be, as a gain (0 to 1). Well under full scale. */
export const MAX_GAIN = 0.2
/** A tone's peak: never above the ceiling. */
export const PEAK_GAIN = 0.16
export const ATTACK_S = 0.02
export const RELEASE_S = 0.06
export const MIN_HZ = 100
export const MAX_HZ = 2100
export const MIN_TONE_MS = 60
export const MAX_TONE_MS = 3000
export const MAX_GAP_MS = 2000
export const MAX_SEQUENCE_STEPS = 12
/** A tone must start within this long after a tap, key press or touch. */
export const GESTURE_WINDOW_MS = 1500
/** How long to wait for a suspended AudioContext to start before calling it blocked. */
export const RESUME_TIMEOUT_MS = 800
/** Scheduled a moment ahead so the first attack is never cut. */
const LEAD_S = 0.05

export interface ToneStep { hz: number; ms: number; gapMs?: number }

export type PlayOutcome =
  | { ok: true; status: 'finished' | 'stopped' }
  | { ok: false; reason: 'unsupported' | 'no-gesture' | 'invalid' | 'suspended' }

// ── Pitch: equal temperament, A4 = 440 Hz ────────────────────────────────────

const SEMITONE: Record<string, number> = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 }

/** The frequency of a MIDI note number (A4 = 69 = 440 Hz). */
export function midiHz(midi: number): number {
  return 440 * Math.pow(2, (midi - 69) / 12)
}

/** The MIDI number of a note name such as "C4", "F#3" or "Bb5", or null. */
export function noteMidi(name: string): number | null {
  const m = /^([A-Ga-g])([#♯b♭]?)(-?\d)$/.exec(name.trim())
  if (!m) return null
  const accidental = m[2] === '#' || m[2] === '♯' ? 1 : m[2] === 'b' || m[2] === '♭' ? -1 : 0
  return 12 * (Number(m[3]) + 1) + SEMITONE[m[1].toUpperCase()] + accidental
}

/** The frequency of a note name; NaN for anything that is not one. */
export function noteHz(name: string): number {
  const midi = noteMidi(name)
  return midi === null ? NaN : midiHz(midi)
}

// ── State ────────────────────────────────────────────────────────────────────

interface FakeableContext {
  readonly currentTime: number
  readonly state: string
  readonly destination: AudioNode
  resume(): Promise<void>
  createOscillator(): OscillatorNode
  createGain(): GainNode
}
type ContextFactory = () => FakeableContext | null

interface Active { osc: OscillatorNode; gain: GainNode }

let factory: ContextFactory = defaultFactory
let clock: () => number = () => (typeof performance !== 'undefined' ? performance.now() : Date.now())
let ctx: FakeableContext | null = null
let master: GainNode | null = null
let lastGestureAt = -Infinity
let listening = false
const active = new Set<Active>()
const pending = new Set<() => void>()
let timers: ReturnType<typeof setTimeout>[] = []
let generation = 0
let voiceGuard: { stop: () => void; isSpeaking: () => boolean } | null = null

function defaultFactory(): FakeableContext | null {
  const g = globalThis as unknown as { AudioContext?: new () => FakeableContext; webkitAudioContext?: new () => FakeableContext }
  const Ctor = g.AudioContext ?? g.webkitAudioContext
  return Ctor ? new Ctor() : null
}

/** Whether this browser can make tones at all. */
export function toneSupported(): boolean {
  const g = globalThis as unknown as { AudioContext?: unknown; webkitAudioContext?: unknown }
  if (factory !== defaultFactory) return true
  return typeof g.AudioContext === 'function' || typeof g.webkitAudioContext === 'function'
}

function noteGesture() { lastGestureAt = clock() }

/** True while a tap, key press or touch is recent enough to start a tone. */
export function gestureIsFresh(): boolean {
  return clock() - lastGestureAt <= GESTURE_WINDOW_MS
}

function installListeners() {
  if (listening || typeof window === 'undefined') return
  listening = true
  // Capture phase and passive, so it sees the tap before the handler that plays.
  for (const type of ['pointerdown', 'touchstart', 'keydown', 'click']) {
    window.addEventListener(type, noteGesture, { capture: true, passive: true })
  }
  // A page that is hidden makes no sound.
  if (typeof document !== 'undefined') {
    document.addEventListener('visibilitychange', () => { if (document.hidden) stopAllTones() })
  }
  window.addEventListener('pagehide', () => stopAllTones())
}
installListeners()

/** Screens register Bede's voice here: tones stop it first and never overlap it. */
export function setVoiceGuard(guard: { stop: () => void; isSpeaking: () => boolean } | null) {
  voiceGuard = guard
}

// ── Playing ──────────────────────────────────────────────────────────────────

function validStep(step: ToneStep): boolean {
  return Number.isFinite(step.hz) && step.hz >= MIN_HZ && step.hz <= MAX_HZ
    && Number.isFinite(step.ms) && step.ms >= MIN_TONE_MS && step.ms <= MAX_TONE_MS
    && (step.gapMs === undefined || (Number.isFinite(step.gapMs) && step.gapMs >= 0 && step.gapMs <= MAX_GAP_MS))
}

function ensureContext(): FakeableContext | null {
  if (ctx) return ctx
  const made = factory()
  if (!made) return null
  ctx = made
  master = made.createGain()
  master.gain.setValueAtTime(MAX_GAIN, 0)
  master.connect(made.destination)
  return made
}

/**
 * Plays steps one after another. Resolves when they finish, or are stopped.
 * Refuses (and makes no sound) without a recent tap, key press or touch, on a
 * browser with no Web Audio, on a step outside the safe range, or while the
 * browser keeps the audio context suspended.
 */
export async function playSequence(steps: ToneStep[]): Promise<PlayOutcome> {
  if (!toneSupported()) return { ok: false, reason: 'unsupported' }
  if (!gestureIsFresh()) return { ok: false, reason: 'no-gesture' }
  if (steps.length === 0 || steps.length > MAX_SEQUENCE_STEPS || !steps.every(validStep)) {
    return { ok: false, reason: 'invalid' }
  }
  // Bede's voice goes quiet first, and a tone never starts over it.
  voiceGuard?.stop()
  if (voiceGuard?.isSpeaking()) {
    // stop() has been asked for; the state clears on the next render, so a
    // second look is the honest answer to "is it still talking".
    await new Promise((r) => setTimeout(r, 0))
    if (voiceGuard.isSpeaking()) return { ok: false, reason: 'suspended' }
  }
  stopAllTones()
  const context = ensureContext()
  if (!context) return { ok: false, reason: 'unsupported' }
  const mine = ++generation
  restorePlaybackAudioSession()
  // Resumed synchronously inside the gesture; only the waiting is async.
  const resumed = context.state === 'running'
    ? Promise.resolve()
    : context.resume().catch(() => undefined)
  if (context.state !== 'running') {
    await Promise.race([resumed, new Promise((r) => setTimeout(r, RESUME_TIMEOUT_MS))])
    if (context.state !== 'running') return { ok: false, reason: 'suspended' }
  }
  if (mine !== generation) return { ok: true, status: 'stopped' }

  let t = context.currentTime + LEAD_S
  for (const step of steps) {
    const seconds = step.ms / 1000
    const osc = context.createOscillator()
    const gain = context.createGain()
    osc.type = 'sine'
    osc.frequency.setValueAtTime(step.hz, t)
    const attack = Math.min(ATTACK_S, seconds / 3)
    const release = Math.min(RELEASE_S, seconds / 3)
    gain.gain.setValueAtTime(0, t)
    gain.gain.linearRampToValueAtTime(PEAK_GAIN, t + attack)
    gain.gain.setValueAtTime(PEAK_GAIN, t + seconds - release)
    gain.gain.linearRampToValueAtTime(0, t + seconds)
    osc.connect(gain)
    gain.connect(master as GainNode)
    const entry: Active = { osc, gain }
    active.add(entry)
    osc.onended = () => {
      active.delete(entry)
      try { osc.disconnect(); gain.disconnect() } catch { /* already gone */ }
    }
    osc.start(t)
    osc.stop(t + seconds + 0.02)
    t += seconds + (step.gapMs ?? 0) / 1000
  }

  const totalMs = (t - context.currentTime) * 1000
  return new Promise<PlayOutcome>((resolve) => {
    const done = (status: 'finished' | 'stopped') => {
      pending.delete(stopped)
      resolve({ ok: true, status })
    }
    const stopped = () => done('stopped')
    pending.add(stopped)
    timers.push(setTimeout(() => done('finished'), totalMs))
  })
}

/** One tone. */
export function playTone(hz: number, ms: number): Promise<PlayOutcome> {
  return playSequence([{ hz, ms }])
}

/** Ends every tone now, with a very short fade, and settles every waiting play. */
export function stopAllTones() {
  generation += 1
  for (const id of timers) clearTimeout(id)
  timers = []
  if (ctx) {
    const now = ctx.currentTime
    for (const { osc, gain } of active) {
      try {
        gain.gain.cancelScheduledValues(now)
        gain.gain.setTargetAtTime(0, now, 0.01)
        osc.stop(now + 0.06)
      } catch { /* already stopped */ }
    }
  }
  const waiting = [...pending]
  pending.clear()
  for (const settle of waiting) settle()
}

/** What the tests may reach. Nothing shipped calls these. */
export const __test = {
  reset(next?: { factory?: ContextFactory; clock?: () => number }) {
    stopAllTones()
    active.clear()
    ctx = null
    master = null
    lastGestureAt = -Infinity
    voiceGuard = null
    factory = next?.factory ?? defaultFactory
    clock = next?.clock ?? (() => (typeof performance !== 'undefined' ? performance.now() : Date.now()))
  },
  noteGesture,
  activeCount: () => active.size,
}
