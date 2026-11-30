/**
 * The pieces Bede speaks a line in.
 *
 * MIRRORED from homeschool-tutor/src/utils/speechPieces.ts, byte for byte
 * apart from this note; speechPieces.test.ts runs both copies and fails if
 * they disagree. The demo speaks in the same local voice as the app (owner
 * direction 2026-11-30), so it needs the same pieces.
 */

/**
 * A line is spoken a piece at a time: requested in order, the next piece
 * fetched while the current one plays, and played back to back (owner
 * ruling 2026-11-30, docs/DECISIONS.md entry 46). Bede's local voice
 * (Kokoro, voice-service/) takes a few seconds per sentence on a family's
 * own computer, so a whole 1,500-character reply asked for at once took far
 * longer than SPEAK_REQUEST_TIMEOUT_MS and was silent. A piece is a sentence
 * (short sentences joined up to the limit; a long one split at a comma or a
 * space). The first piece is kept shorter so the first sound starts soon.
 * Measured in real Chromium against the real voice: docs/VOICE_SETUP.md,
 * "Long replies are spoken a piece at a time".
 */
export const FIRST_PIECE_MAX_CHARS = 120
export const PIECE_MAX_CHARS = 220

function cutLong(sentence: string, limit: number): string[] {
  const out: string[] = []
  let rest = sentence.trim()
  while (rest.length > limit) {
    const window = rest.slice(0, limit + 1)
    let cut = window.lastIndexOf(', ')
    if (cut < limit / 3) cut = window.lastIndexOf(' ')
    cut = cut > 0 ? cut + 1 : limit
    out.push(rest.slice(0, cut).trim())
    rest = rest.slice(cut).trim()
  }
  if (rest) out.push(rest)
  return out
}

/** The pieces a line is spoken in, in order. Joined back with spaces they
 *  are the line's own words; none is longer than its limit. */
export function splitForSpeech(text: string, firstMax = FIRST_PIECE_MAX_CHARS, max = PIECE_MAX_CHARS): string[] {
  const sentences = text.replace(/\s+/g, ' ').trim().split(/(?<=[.!?;:])\s+/).filter(Boolean)
  const pieces: string[] = []
  let current = ''
  for (const sentence of sentences) {
    const limit = pieces.length === 0 ? firstMax : max
    for (const part of cutLong(sentence, limit)) {
      const lim = pieces.length === 0 ? firstMax : max
      if (current && current.length + 1 + part.length <= lim) {
        current = `${current} ${part}`
      } else {
        if (current) pieces.push(current)
        current = part
      }
    }
  }
  if (current) pieces.push(current)
  return pieces
}

/**
 * Speaking a reply WHILE it streams (owner direction 2026-11-30). A reply
 * used to be spoken only once it had finished streaming, so the first sound
 * waited for the whole reply. Now each chunk of text is fed in as it
 * arrives, and a piece is handed to the voice as soon as it is complete:
 *
 * - the first piece is the first clause: at least STREAM_FIRST_MIN_WORDS
 *   words ending at a clause break (`, ; : . ! ?`), or
 *   STREAM_FIRST_MAX_WORDS words, whichever comes first, so the first sound
 *   comes after a few words rather than a whole sentence;
 * - every later piece ends at a sentence end (`. ! ?` or a line break), or at
 *   about STREAM_PIECE_MAX_WORDS words (at the last clause break past half
 *   that, else at that word).
 *
 * A piece is never cut inside a *stage direction* (an odd number of `*`
 * before the cut), so stripSpokenMarkers can still drop it whole. A break
 * only counts once the next character has arrived and is a space, so "3.5"
 * or a word still streaming is never split. Joined with spaces, the pieces
 * are the reply's own words in order. Pure: no audio, no requests.
 */
export const STREAM_FIRST_MIN_WORDS = 6
export const STREAM_FIRST_MAX_WORDS = 12
export const STREAM_PIECE_MAX_WORDS = 40
/** A piece is also never longer than this, whatever its words (the API takes
 *  at most 2000 characters a line). */
export const STREAM_PIECE_MAX_CHARS = 600

const CLOSERS = /["'”’)\]]+$/

function endsWith(word: string, marks: string): boolean {
  const bare = word.replace(CLOSERS, '')
  return bare.length > 0 && marks.includes(bare[bare.length - 1])
}

export interface SpeechStreamChunker {
  /** Feed the next streamed text; returns the pieces it completed. */
  push(text: string): string[]
  /** The stream ended: returns whatever is left as a last piece. */
  end(): string[]
}

export function createSpeechChunker(): SpeechStreamChunker {
  let buffer = ''
  let pieceCount = 0

  const tidy = (s: string) => s.replace(/\s+/g, ' ').trim()
  const take = (piece: string, out: string[]) => {
    const clean = tidy(piece)
    if (!clean) return
    for (const part of cutLong(clean, STREAM_PIECE_MAX_CHARS)) out.push(part)
    pieceCount += 1
  }

  // Where the next complete piece in `buffer` ends (the index just after its
  // last character), or -1 when no piece is complete yet.
  const nextCut = (): number => {
    const first = pieceCount === 0
    let words = 0
    let stars = 0
    let lastClause = -1
    const re = /\S+(?=\s)/g
    let m: RegExpExecArray | null
    while ((m = re.exec(buffer)) !== null) {
      const word = m[0]
      const at = m.index + word.length
      words += 1
      for (const ch of word) if (ch === '*') stars += 1
      if (stars % 2 === 1) continue // inside a stage direction
      // A line break straight after a word ends a piece like a full stop.
      const lineBreak = /^[ \t]*\n/.test(buffer.slice(at))
      if (first) {
        if (words >= STREAM_FIRST_MIN_WORDS && (endsWith(word, ',;:.!?') || lineBreak)) return at
        if (words >= STREAM_FIRST_MAX_WORDS) return at
      } else {
        if (endsWith(word, '.!?') || lineBreak) return at
        if (endsWith(word, ',;:') && words >= STREAM_PIECE_MAX_WORDS / 2) lastClause = at
        if (words >= STREAM_PIECE_MAX_WORDS) return lastClause > 0 ? lastClause : at
      }
    }
    return -1
  }

  return {
    push(text: string): string[] {
      const out: string[] = []
      buffer += text
      for (let cut = nextCut(); cut > 0; cut = nextCut()) {
        take(buffer.slice(0, cut), out)
        buffer = buffer.slice(cut)
      }
      return out
    },
    end(): string[] {
      const out: string[] = []
      take(buffer, out)
      buffer = ''
      return out
    },
  }
}
