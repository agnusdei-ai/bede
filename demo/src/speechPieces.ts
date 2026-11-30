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
