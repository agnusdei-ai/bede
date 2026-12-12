import { noteHz, playSequence, playTone, stopAllTones, toneSupported } from './toneEngine'

/**
 * Instrument Practice's one door to the tone engine (utils/toneEngine.ts).
 * Every note of a phrase is the same length and nothing here, or anywhere in
 * the round, measures when or how fast a key was pressed. These helpers must
 * be called inside the tap handler, since the engine plays only within a
 * moment of a real tap.
 */

/** One key's length, and the gap between the notes of a phrase. Fixed. */
export const KEY_MS = 450
export const PHRASE_NOTE_MS = 520
export const PHRASE_GAP_MS = 140

export { stopAllTones, toneSupported }

/** The pitch of a key id such as "C4" or "F#3", or NaN. */
export function keyHz(id: string): number {
  return noteHz(id)
}

/** The sound of one key the student pressed. Resolves true when it played. */
export async function playKey(id: string): Promise<boolean> {
  const result = await playTone(keyHz(id), KEY_MS)
  return result.ok
}

/** A phrase, one key at a time, each the same length. `onStep` is called as
 * each note begins, for lighting the key (the picture only; with no sound the
 * keys still light). `silent` lights the keys with no sound (sound turned off).
 * `played` resolves true when the sound was made and false
 * when it was unsupported, blocked, stopped or silent. `cancel` ends it at once. */
export function playPhrase(ids: string[], onStep?: (index: number) => void, silent = false): { played: Promise<boolean>; cancel: () => void } {
  const steps = ids.map((id) => ({ hz: keyHz(id), ms: PHRASE_NOTE_MS, gapMs: PHRASE_GAP_MS }))
  const timers: ReturnType<typeof setTimeout>[] = []
  ids.forEach((_, i) => timers.push(setTimeout(() => onStep?.(i), i * (PHRASE_NOTE_MS + PHRASE_GAP_MS))))
  const cancel = () => { timers.forEach(clearTimeout); stopAllTones() }
  const played = silent
    ? new Promise<boolean>((resolve) => timers.push(setTimeout(() => resolve(false), ids.length * (PHRASE_NOTE_MS + PHRASE_GAP_MS))))
    : playSequence(steps).then((r) => r.ok && r.status === 'finished', () => false)
  return { played, cancel }
}
