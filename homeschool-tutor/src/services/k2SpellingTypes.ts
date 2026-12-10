// Wire types for Sound Time's spelling step, grades 1 and 2
// (homeschool-api/services/k2_practice/phonics.py's build_spelling_*).

export interface SpellingTask {
  phase?: 'together' | 'your_turn'
  index?: number
  /** The spoken instruction. Its `word` is spoken, never shown. */
  prompt: { key: string; args: Record<string, string> }
  /** The word's picture and how many tiles the word takes. */
  display: { kind: 'picture'; icon: string; slots: number }
  /** The letter tiles to choose from, in the order to show them. */
  tiles: string[]
  /** A spoken cue for each tile. Never sent in "Your turn". */
  tile_sounds?: string[]
}

export interface SpellingLesson {
  lesson_id: string
  area: 'spelling'
  level: '1' | '2'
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
