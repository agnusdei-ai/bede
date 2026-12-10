// Wire types for Latin and Greek practice (homeschool-api/services/classical_practice.py).
// Shared, byte for byte, with the public demo's copy (demo/src/classicalParity.test.ts).

export type ClassicalLanguage = 'latin' | 'greek'

export interface ClassicalTask {
  kind: 'letter_name' | 'letter_sound' | 'meaning' | 'transliteration' | 'line'
  /** The Latin or Greek, exactly as the fixed text stores it. Shown, and
   * never handed to the voice when it is Greek. */
  shown: string
  /** A Greek word's transliteration, shown beside it ('' otherwise). */
  translit: string
  /** A line's reference ('' otherwise). */
  ref: string
  choices: string[]
  /** The instruction's key and the words the voice may say with it. The
   * server never puts Greek letters in these. */
  prompt: { key: string; args: Record<string, string> }
}

export interface ClassicalLesson {
  lesson_id: string
  language: ClassicalLanguage
  band: 'K-2' | '3-5' | '6-8' | '9-12'
  your_turn_tries: number
  watch: ClassicalTask & { answer: { choice: string } }
  together: ClassicalTask[]
  your_turn: ClassicalTask[]
}

export interface ClassicalAnswerResult {
  understood: boolean
  correct: boolean
  tries_left?: number
  reveal?: { choice: string }
  recorded?: boolean
  practice_only?: boolean
}

export interface ClassicalPracticeTransport {
  load: () => Promise<ClassicalLesson>
  answer: (lessonId: string, phase: 'together' | 'your_turn', index: number, choice: string) => Promise<ClassicalAnswerResult>
}

/** Greek letters, which the voice never says. */
const GREEK = /[Ͱ-Ͽἀ-῿]/
export const hasGreek = (text: string) => GREEK.test(text)
