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
 *    governor lowers how many are fetched ahead (2, then 1, then 0) when a
 *    piece was slow or failed, and raises it again after a few quick ones.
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

/** A piece slower than this lowers the read-ahead. A healthy voice answers a
 *  piece of up to 220 characters in about 3 to 4 seconds on the demo's
 *  hardware; the backlog seen on 2026-12-11 took 6 to 12 seconds. */
export const SLOW_PIECE_MS = 6000
/** Quick pieces in a row before the read-ahead goes back up one step. */
export const RECOVER_AFTER = 3
export const MAX_AHEAD = 2

export class ReadAheadGovernor {
  private level = MAX_AHEAD
  private quick = 0
  /** How many pieces after the playing one may be fetched now. */
  ahead(): number { return this.level }
  /** A piece that was really requested and finished or failed; never a
   *  piece dropped by stop(), and never a cache hit. */
  record(ms: number, ok: boolean): void {
    if (!ok || ms > SLOW_PIECE_MS) {
      this.quick = 0
      this.level = Math.max(0, this.level - 1)
      return
    }
    this.quick += 1
    if (this.quick >= RECOVER_AFTER && this.level < MAX_AHEAD) {
      this.level += 1
      this.quick = 0
    }
  }
  reset(): void { this.level = MAX_AHEAD; this.quick = 0 }
}

export const governor = new ReadAheadGovernor()
