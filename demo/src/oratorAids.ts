/**
 * Orator's Studio's memorization aids, chosen by the child: the full text,
 * then first letters only, then blanks, then nothing at all. A line the
 * child asks to see ("Show a line") is shown in full whatever the aid.
 */
export type Aid = 'full' | 'first_letters' | 'blanks' | 'hidden'
export const AIDS: readonly Aid[] = ['full', 'first_letters', 'blanks', 'hidden']

const LETTER = /[\p{L}\p{N}]/u

/** One word under an aid: punctuation around the word is kept. */
function word(part: string, aid: Aid): string {
  if (aid === 'full') return part
  let first = true
  return Array.from(part).map((ch) => {
    if (!LETTER.test(ch)) return ch
    if (aid === 'first_letters') {
      if (first) { first = false; return ch }
      return ''
    }
    return '_'
  }).join('')
}

/** A line of the passage as the chosen aid shows it ('' when hidden). */
export function applyAid(line: string, aid: Aid): string {
  if (aid === 'hidden') return ''
  return line.split(/(\s+)/).map((part) => (part.trim() ? word(part, aid) : part)).join('')
}

/** m:ss for the count-up timer. It only ever counts up from zero. */
export function elapsedLabel(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds))
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`
}

/** The language a passage is transcribed in. */
export function speechLanguage(lang: string): string {
  return lang === 'es' ? 'es-MX' : lang === 'la' ? 'la' : 'en-US'
}

/** Whether this turn is the child's: their own part, a line every part says
 * together, or the only voice of a passage with one speaker. */
export function isMine(speaker: string | null, part: string | null): boolean {
  return speaker === null || speaker === 'All' || speaker === part
}

/** The kind of a file a student adds for their own passage, from its type or
 * name, or null for any other file. The server judges the file again by its
 * bytes, scans it and refuses anything else; this only picks the request. */
export function ownFileKind(file: { name: string; type: string }): 'txt' | 'pdf' | 'image' | null {
  const name = file.name.toLowerCase()
  if (file.type === 'application/pdf' || name.endsWith('.pdf')) return 'pdf'
  if (file.type === 'text/plain' || name.endsWith('.txt')) return 'txt'
  if (['image/jpeg', 'image/png'].includes(file.type) || /\.(jpe?g|png)$/.test(name)) return 'image'
  return null
}

/** The largest file a student may add: a photo (6 MB) or a PDF or text file
 * (5 MB), as the server allows. */
export const OWN_FILE_MAX_BYTES = { image: 6_000_000, pdf: 5_000_000, txt: 5_000_000 } as const
