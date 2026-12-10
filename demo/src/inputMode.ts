/**
 * How the child answered on one lesson turn, sent as TutorRequest.input_mode
 * and stored only in the work-ledger rows that turn writes
 * (services/diagnostic/activity.py on the server). Never shown to the child
 * and never put in a prompt.
 *
 * Worked out from what the app already knows, never asked of the child:
 *   - a drawing or picture is attached  -> "drawn"
 *   - the words came from the microphone -> "spoken"
 *   - the child typed in the chat box   -> "typed"
 *   - anything else (Bede's opener, the quiet-time nudge, a practice
 *     answer, text read out of an uploaded file) -> null, which stores
 *     nothing. Missing stays missing; it is never guessed.
 *
 * A picture wins over speech because the picture is the work the child is
 * handing in on that turn.
 *
 * The demo carries a byte-identical copy (demo/src/inputMode.ts), asserted by
 * demo/src/inputMode.test.ts.
 */
export type InputMode = 'typed' | 'spoken' | 'drawn'

export const INPUT_MODES: readonly InputMode[] = ['typed', 'spoken', 'drawn']

export function turnInputMode({
  picture,
  voice,
  typed,
}: {
  /** A drawing or photo is attached to this turn. */
  picture: boolean
  /** The words came from the microphone. */
  voice: boolean
  /** The child typed the words in the chat box. */
  typed: boolean
}): InputMode | null {
  if (picture) return 'drawn'
  if (voice) return 'spoken'
  if (typed) return 'typed'
  return null
}
