// Wire types for Sound Time's spelling step, kindergarten to grade 2
// (homeschool-api/services/k2_practice/phonics.py's build_spelling_*).

export interface SpellingTask {
  phase?: 'together' | 'your_turn'
  index?: number
  /** The spoken instruction. Its `word` (or, for "the letter for a sound",
   * its `sound`) is spoken, never shown. `key` is the question kind:
   * `spell_word` (grades 1 and 2) or one of kindergarten's four. */
  prompt: { key: SpellingKind; args: Record<string, string> }
  /** The picture (none for a sound-only question), how many tiles the
   * answer takes, and, for sound boxes, each box's sound (never sent in
   * "Your turn"). */
  display: { kind: 'picture' | 'sound'; icon?: string; slots: number; box_sounds?: string[] }
  /** The letter tiles to choose from, in the order to show them. */
  tiles: string[]
  /** A spoken cue for each tile. Never sent in "Your turn". */
  tile_sounds?: string[]
}

export type SpellingKind =
  | 'spell_word' | 'letter_for_sound' | 'beginning_letter' | 'ending_letter' | 'sound_boxes'

export interface SpellingLesson {
  lesson_id: string
  area: 'spelling'
  level: 'K' | '1' | '2'
  domain: string
  your_turn_tries: number
  watch: SpellingTask & { answer: { tiles: number[] } }
  together: SpellingTask[]
  your_turn: SpellingTask[]
}

export interface SpellingAnswerResult {
  understood: boolean
  correct: boolean
  tries_left?: number
  reveal?: { tiles: number[] }
  recorded?: boolean
  practice_only?: boolean
}

/** Where the spelling step comes from and where its answers go. An answer
 * is the tile positions tapped, in order: never typed or spoken text. */
export interface SpellingPracticeTransport {
  load: () => Promise<SpellingLesson>
  answer: (lessonId: string, phase: 'together' | 'your_turn', index: number, tiles: number[]) => Promise<SpellingAnswerResult>
}
