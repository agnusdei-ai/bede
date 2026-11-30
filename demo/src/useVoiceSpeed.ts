import { useCallback, useEffect, useState } from 'react'

/**
 * How fast Bede's voice plays: Slow, Normal or Faster. The child's own
 * per-device choice, kept the same way as the voice mode and chat theme
 * (useVoiceModePreference.ts, useChatTheme.ts): straight to localStorage,
 * never to the server, never into a prompt. It is not a parent setting.
 *
 * It changes PLAYBACK speed only. useTextToSpeech multiplies the audio
 * element's playbackRate by the chosen value, with pitch kept, so Bede still
 * sounds like Bede at every speed. Bede's own pace (the voice's base speed,
 * set on the server) is untouched, and nothing else moves: a practice
 * round's own timing, the lesson clock, and what Bede says all stay as they
 * were.
 */

export type VoiceSpeed = 'slow' | 'normal' | 'faster'

/** The playback-rate multiplier for each choice (owner request: slow 0.5,
 *  normal 1.0, faster 1.5). */
export const VOICE_SPEED_RATES: Record<VoiceSpeed, number> = {
  slow: 0.5,
  normal: 1,
  faster: 1.5,
}

/** The order the control shows them in, slowest first. */
export const VOICE_SPEEDS: readonly VoiceSpeed[] = ['slow', 'normal', 'faster']

export const VOICE_SPEED_STORAGE_KEY = 'bede-voice-speed'
export const DEFAULT_VOICE_SPEED: VoiceSpeed = 'normal'

/** Fired on window whenever the choice changes, so every instance of the
 *  hook, and the voice that is speaking right now, follow at once. */
export const VOICE_SPEED_CHANGE_EVENT = 'bede-voice-speed-change'

const isVoiceSpeed = (v: unknown): v is VoiceSpeed =>
  v === 'slow' || v === 'normal' || v === 'faster'

/** The stored choice, or Normal when nothing (or nothing sensible) is
 *  stored, or storage cannot be read at all. */
export function readVoiceSpeed(): VoiceSpeed {
  try {
    const stored = localStorage.getItem(VOICE_SPEED_STORAGE_KEY)
    return isVoiceSpeed(stored) ? stored : DEFAULT_VOICE_SPEED
  } catch {
    return DEFAULT_VOICE_SPEED
  }
}

// What a tap chose in this tab. Kept beside storage so a tap still works
// when storage throws (private browsing, locked-down webviews): the line
// Bede speaks next follows the tap even though it is not remembered.
let chosenThisTab: VoiceSpeed | null = null

/** The rate the next line plays at. Read by useTextToSpeech at play time. */
export function currentVoiceRate(): number {
  return VOICE_SPEED_RATES[chosenThisTab ?? readVoiceSpeed()]
}

/** Test seam: forget a choice made in this tab. */
export function resetVoiceSpeedForTests() { chosenThisTab = null }

export function useVoiceSpeed() {
  const [speed, setSpeedState] = useState<VoiceSpeed>(() => chosenThisTab ?? readVoiceSpeed())

  useEffect(() => {
    const onChange = () => setSpeedState(chosenThisTab ?? readVoiceSpeed())
    window.addEventListener(VOICE_SPEED_CHANGE_EVENT, onChange)
    return () => window.removeEventListener(VOICE_SPEED_CHANGE_EVENT, onChange)
  }, [])

  const setSpeed = useCallback((next: VoiceSpeed) => {
    if (!isVoiceSpeed(next)) return
    chosenThisTab = next
    setSpeedState(next)
    try {
      localStorage.setItem(VOICE_SPEED_STORAGE_KEY, next)
    } catch {
      // Best-effort: the choice holds for this tab and resets next visit.
    }
    window.dispatchEvent(new Event(VOICE_SPEED_CHANGE_EVENT))
  }, [])

  return { speed, setSpeed, rate: VOICE_SPEED_RATES[speed] }
}
