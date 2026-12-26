/**
 * Two small helpers for Bede's voice, shared by the app and the demo
 * (`demo/src/speechCache.ts` is this file byte for byte; a parity test checks
 * it). Neither touches the network or any storage.
 *
 * 1. The SESSION-ONLY SPEECH CACHE. A line Bede has already spoken this
 *    sign-in is kept in the browser's memory so saying it again (Orator's
 *    Studio "hear again", a prayer or poem line said twice) is instant and
 *    asks the server for nothing. Owner ruling 2026-12-11: audio of any part
 *    of the conversation may be kept for the session, because nothing is
 *    kept once the session ends.
 *      - Memory only. Never localStorage, sessionStorage, IndexedDB, the
 *        Cache API or a service worker, and never sent anywhere.
 *      - Bounded by bytes and by number of lines; the least recently used
 *        goes first.
 *      - Gone at sign-out, session end, forced or idle sign-out, idle
 *        sleep, and when the page is hidden for good (pagehide).
 *      - The key is the exact text of the request, the sign-in it was made
 *        under (so one sign-in never hears another's audio) and the speed
 *        the child had chosen, so changing speed is a miss. The whole text
 *        is the key, not a hash of it, so two lines can never be mistaken
 *        for each other.
 *      - Only a finished 200 with audio is kept. A silent (204), failed,
 *        timed-out or aborted request is never cached.
 *
 * 2. The READ-AHEAD GOVERNOR. Pieces of a reply are fetched while the one
 *    before plays (PREFETCH_AHEAD of them). The voice speaks one line at a
 *    time, so on a small server that read-ahead can queue work faster than
 *    the voice finishes it, and every later line then waits behind it. The
 *    governor keeps one piece ahead whenever the voice is keeping up with
 *    the audio it makes, drops to none only after a failed or silent piece,
 *    and holds two only while synthesis is clearly faster than playback.
 *    It changes only how many requests are in flight, never what is said.
 */

export const SPEECH_CACHE_MAX_BYTES = 24 * 1024 * 1024
export const SPEECH_CACHE_MAX_ENTRIES = 200

export class SpeechCache {
  private entries = new Map<string, Blob>()
  private bytes = 0
  constructor(private maxBytes = SPEECH_CACHE_MAX_BYTES, private maxEntries = SPEECH_CACHE_MAX_ENTRIES) {}

  get(key: string): Blob | null {
    const blob = this.entries.get(key)
    if (!blob) return null
    this.entries.delete(key) // most recently used goes last
    this.entries.set(key, blob)
    return blob
  }

  set(key: string, blob: Blob): void {
    if (!blob || blob.size <= 0 || blob.size > this.maxBytes) return
    const old = this.entries.get(key)
    if (old) { this.bytes -= old.size; this.entries.delete(key) }
    this.entries.set(key, blob)
    this.bytes += blob.size
    for (const [k, v] of this.entries) {
      if (this.bytes <= this.maxBytes && this.entries.size <= this.maxEntries) break
      this.entries.delete(k)
      this.bytes -= v.size
    }
  }

  clear(): void { this.entries.clear(); this.bytes = 0 }
  get size(): number { return this.entries.size }
  get byteSize(): number { return this.bytes }
}

export const speechCache = new SpeechCache()

/** The key for one /tutor/speak request: the sign-in, the speed, and the
 *  exact request body. */
export function speechCacheKey(token: string, rate: number, body: string): string {
  return `${token}\u0000${rate}\u0000${body}`
}

/** Forget every kept line (sign-out, session end, idle sleep). */
export function clearSpeechCache(): void {
  speechCache.clear()
  governor.reset()
}

if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
  window.addEventListener('pagehide', () => clearSpeechCache())
}

/** Without a known audio length, a piece slower than this counts as slow. */
export const SLOW_PIECE_MS = 6000
/** Quick pieces in a row before the read-ahead goes back up one step. */
export const RECOVER_AFTER = 3
/** Ok pieces in a row before the read-ahead goes from none back to one. */
export const RECOVER_FROM_NONE = 2
export const MAX_AHEAD = 2
/** Synthesis at most this fraction of the audio it made counts as clearly faster. */
export const CLEARLY_FASTER = 0.6

/** Bytes per second of what /tutor/speak returns: AAC at 56 kbps on the demo,
 *  16-bit mono 24 kHz WAV everywhere else. Measured: 55,850 bytes of AAC is
 *  about 8 seconds. Only an estimate, used to compare synthesis with playback. */
const AAC_BYTES_PER_SECOND = 7000
const WAV_BYTES_PER_SECOND = 48000

export function audioSecondsOf(blob: { size: number; type?: string }): number {
  const rate = (blob.type ?? '').includes('wav') ? WAV_BYTES_PER_SECOND : AAC_BYTES_PER_SECOND
  return blob.size / rate
}

/**
 * How many pieces after the playing one may be asked for now.
 *
 * What matters is whether the voice keeps up with the audio it makes, not how
 * long one piece took. A small server can take 7 to 10 seconds for a piece that
 * plays for 8 to 14, which is slow and still faster than speech: one piece
 * ahead gives continuous speech, and none at all leaves a silence as long as
 * the synthesis (owner trace, 2026-12-11: 9 to 10 second gaps). So:
 *   - a failed, timed out or silent (204) piece drops the read-ahead to none,
 *     and it comes back to one after RECOVER_FROM_NONE ok pieces;
 *   - a piece whose synthesis took longer than the audio it made (a backlog
 *     building up) drops two to one, and never below one;
 *   - two is held only while synthesis is clearly faster than the audio
 *     (CLEARLY_FASTER), and returns after RECOVER_AFTER such pieces.
 * With no audio length the old absolute limit SLOW_PIECE_MS decides.
 */
export class ReadAheadGovernor {
  private level = MAX_AHEAD
  private quick = 0
  ahead(): number { return this.level }
  /** A piece that was really requested and finished or failed; never a
   *  piece dropped by stop(), and never a cache hit. */
  record(ms: number, ok: boolean, audioSeconds?: number): void {
    if (!ok) {
      this.quick = 0
      this.level = 0
      return
    }
    // Under a second the byte estimate means nothing (a real piece is longer).
    const known = audioSeconds !== undefined && audioSeconds >= 1
    const slow = known ? ms > audioSeconds * 1000 : ms > SLOW_PIECE_MS
    const fast = known ? ms <= audioSeconds * 1000 * CLEARLY_FASTER : false
    if (slow) {
      this.quick = 0
      if (this.level > 1) this.level = 1
      return
    }
    this.quick += 1
    if (this.level === 0 && this.quick >= RECOVER_FROM_NONE) {
      this.level = 1
      this.quick = 0
    } else if (this.level === 1 && fast && this.quick >= RECOVER_AFTER) {
      this.level = MAX_AHEAD
      this.quick = 0
    } else if (!fast && this.level === 1) {
      this.quick = 0 // only clearly faster pieces count toward two
    }
  }
  reset(): void { this.level = MAX_AHEAD; this.quick = 0 }
}

export const governor = new ReadAheadGovernor()
