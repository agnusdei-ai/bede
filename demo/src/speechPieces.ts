/**
 * The pieces Bede speaks a line in.
 *
 * MIRRORED from homeschool-tutor/src/utils/speechPieces.ts, byte for byte
 * apart from this note; speechPieces.test.ts runs both copies and fails if
 * they disagree. The demo speaks in the same local voice as the app (owner
 * direction 2026-11-30), so it needs the same pieces.
 */

/**
 * A line is spoken a piece at a time: requested in order, up to
 * PREFETCH_AHEAD pieces fetched while the current one plays, and played back
 * to back (owner ruling 2026-11-30, docs/DECISIONS.md entry 46). Bede's local
 * voice (Kokoro, voice-service/) takes a few seconds per sentence on a
 * family's own computer, so a whole 1,500-character reply asked for at once
 * took far longer than SPEAK_REQUEST_TIMEOUT_MS and was silent.
 *
 * A piece is made of WHOLE sentences (owner direction 2026-12-02): each piece
 * is synthesized as its own clip, so a sentence cut in two is heard as two
 * clips with a join in the middle of a thought, and the voice reads each half
 * without the other half's context ("This is how I like to" / "live." reads
 * "live" as in "a live show"). A sentence is cut only when it is longer than
 * a piece may be, and then at its latest comma or clause break, never inside
 * a word. Measured against the real voice: docs/VOICE_SETUP.md, "Keeping
 * Bede's voice smooth on a slow connection".
 */
export const FIRST_PIECE_MAX_CHARS = 120
export const PIECE_MAX_CHARS = 220
/** How many pieces may be fetched or waiting, ahead of the one playing. */
export const PREFETCH_AHEAD = 2

// A full stop after these is not the end of a sentence. When unsure, a stop is
// treated as NOT an end: a missed end only makes a piece longer, while a
// wrong one cuts a sentence in two.
const ABBREVIATIONS = new Set([
  'mr', 'mrs', 'ms', 'dr', 'st', 'jr', 'sr', 'mt', 'ft', 'vs', 'etc', 'fig', 'vol', 'ch', 'no', 'pp',
  'fr', 'rev', 'prof', 'capt', 'gen', 'col', 'lt', 'sgt', 'gov', 'sen', 'pres',
  'sra', 'srta', 'dra', 'profa', 'gral', 'ud', 'uds',
  'e.g', 'i.e', 'a.m', 'p.m', 'u.s', 'b.c', 'a.d',
])

const CLOSERS = /["'”’)\]]+$/
const OPENERS = /^["'“‘([]+/

/** Whether a word (with any closing quote or bracket) ends a sentence. */
export function endsSentence(word: string): boolean {
  const bare = word.replace(CLOSERS, '')
  const last = bare[bare.length - 1]
  if (last === '!' || last === '?') return true
  if (last !== '.') return false
  const stem = bare.replace(OPENERS, '').replace(/\.+$/, '').toLowerCase()
  if (!stem) return false
  if (/^[a-z]$/.test(stem)) return false // an initial: "J. S. Bach"
  return !ABBREVIATIONS.has(stem)
}

function endsWith(word: string, marks: string): boolean {
  const bare = word.replace(CLOSERS, '')
  return bare.length > 0 && marks.includes(bare[bare.length - 1])
}

function cutLong(sentence: string, limit: number): string[] {
  const out: string[] = []
  let rest = sentence.trim()
  while (rest.length > limit) {
    const window = rest.slice(0, limit + 1)
    let cut = Math.max(window.lastIndexOf(', '), window.lastIndexOf('; '), window.lastIndexOf(': '))
    if (cut < limit / 3) cut = window.lastIndexOf(' ')
    cut = cut > 0 ? cut + 1 : limit
    out.push(rest.slice(0, cut).trim())
    rest = rest.slice(cut).trim()
  }
  if (rest) out.push(rest)
  return out
}

/** A line's sentences, in order, cut only at a real sentence end. */
function sentencesOf(text: string): string[] {
  const out: string[] = []
  let current: string[] = []
  for (const word of text.replace(/\s+/g, ' ').trim().split(' ').filter(Boolean)) {
    current.push(word)
    if (endsSentence(word)) { out.push(current.join(' ')); current = [] }
  }
  if (current.length) out.push(current.join(' '))
  return out
}

/** The pieces a line is spoken in, in order. Joined back with spaces they
 *  are the line's own words. Each piece is whole sentences: short ones are
 *  joined up to the limit (lower for the first piece, so the first sound
 *  starts soon), and a sentence is cut only when it alone is longer than
 *  `max`. */
export function splitForSpeech(text: string, firstMax = FIRST_PIECE_MAX_CHARS, max = PIECE_MAX_CHARS): string[] {
  const pieces: string[] = []
  let current = ''
  for (const sentence of sentencesOf(text)) {
    for (const part of cutLong(sentence, max)) {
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
 * Speaking a reply WHILE it streams (owner direction 2026-11-30): each chunk
 * of text is fed in as it arrives, and a piece is handed to the voice as soon
 * as it is complete.
 *
 * - The first piece is the first whole sentence (or the text up to a line
 *   break), joined to the next when it has fewer than STREAM_FIRST_MIN_WORDS
 *   words, so the first sound waits for a sentence, not the whole reply. A
 *   lone "Good morning, Ada!" plays for about a second, less than the next
 *   piece takes to arrive on a slow connection, which left a pause right
 *   after it (measured; docs/VOICE_SETUP.md). Only a sentence longer than
 *   STREAM_LONG_SENTENCE_WORDS is cut: after the last whole sentence in the
 *   piece if there is one, else at its latest clause break (`, ; :`) after
 *   STREAM_FIRST_MIN_WORDS words, else at a word.
 * - Every later piece is whole sentences, joined until it has at least
 *   STREAM_PIECE_MIN_WORDS words: fewer clips means fewer joins. At
 *   STREAM_PIECE_MAX_WORDS it ends at its last sentence end, else at its last
 *   clause break past half that, else at that word.
 *
 * A sentence end is `. ! ?` (with any closing quote or bracket), not after a
 * known abbreviation (St., Mr., e.g.) or an initial. A break only counts once
 * the next character has arrived and is a space, so "3.5" or a word still
 * streaming is never split. A piece is never cut inside a *stage direction*
 * (an odd number of `*` before the cut), so stripSpokenMarkers can still drop
 * it whole. Joined with spaces, the pieces are the reply's own words in order.
 * Pure: no audio, no requests.
 */
export const STREAM_FIRST_MIN_WORDS = 6
export const STREAM_LONG_SENTENCE_WORDS = 30
export const STREAM_PIECE_MIN_WORDS = 12
export const STREAM_PIECE_MAX_WORDS = 40
/** A piece is also never longer than this, whatever its words (the API takes
 *  at most 2000 characters a line). */
export const STREAM_PIECE_MAX_CHARS = 600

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
    let lastSentence = -1
    const re = /\S+(?=\s)/g
    let m: RegExpExecArray | null
    while ((m = re.exec(buffer)) !== null) {
      const word = m[0]
      const at = m.index + word.length
      words += 1
      for (const ch of word) if (ch === '*') stars += 1
      if (stars % 2 === 1) continue // inside a stage direction
      // A line break straight after a word ends a sentence like a full stop.
      const lineBreak = /^[ \t]*\n/.test(buffer.slice(at))
      const sentenceEnd = endsSentence(word) || lineBreak
      if (first) {
        if (sentenceEnd) {
          lastSentence = at
          if (words >= STREAM_FIRST_MIN_WORDS) return at
        } else if (endsWith(word, ',;:') && words >= STREAM_FIRST_MIN_WORDS) {
          lastClause = at
        }
        if (words >= STREAM_LONG_SENTENCE_WORDS) {
          if (lastSentence > 0) return lastSentence
          return lastClause > 0 ? lastClause : at
        }
      } else {
        if (sentenceEnd) {
          lastSentence = at
          if (words >= STREAM_PIECE_MIN_WORDS) return at
        } else if (endsWith(word, ',;:') && words >= STREAM_PIECE_MAX_WORDS / 2) {
          lastClause = at
        }
        if (words >= STREAM_PIECE_MAX_WORDS) {
          if (lastSentence > 0) return lastSentence
          return lastClause > 0 ? lastClause : at
        }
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
