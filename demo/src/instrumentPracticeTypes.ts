// Wire types for the Instrument Practice round (kindergarten to grade 12;
// homeschool-api/services/instrument_practice.py, routers/instrument_practice.py).
// Every word is the server's, in the session's language; every answer is
// checked by the server. The only thing a student sends is the list of keys
// they played, in order: nothing about when, how long or how fast. Only Watch
// and Together carry the keys of the phrase (`guide`); Your turn carries the
// picture and nothing that spells the phrase in keys.

export interface InstrumentKey {
  /** Scientific pitch with the sharp name for a black key: "C4", "F#3". */
  id: string
  /** What is drawn on the key: "C" or "C♯/D♭". */
  label: string
  /** The key in words, both names for a black key. */
  words: string
  black: boolean
}

export interface InstrumentKeyboard {
  octave: number
  /** Whether the black keys are drawn (grades 9-12 only). */
  black: boolean
  /** Which keys carry a letter: every key, or C only. */
  labels: 'all' | 'c'
  keys: InstrumentKey[]
}

export interface PhraseNote {
  /** Steps above the clef's bottom line (every line and every space is one step). */
  position: number
  /** A sign written beside the note: '#', 'b', 'n' (natural), or '' for none. */
  sign: '' | '#' | 'b' | 'n'
}

export type InstrumentFigure =
  | { type: 'names'; words: string[] }
  | {
    type: 'phrase'
    clef: 'treble' | 'bass'
    signature: { kind: 'sharps' | 'flats'; count: number } | null
    notes: PhraseNote[]
  }

export interface InstrumentTask {
  kind: string
  lines: string[]
  question: string
  figure: InstrumentFigure
  keyboard: InstrumentKeyboard
  /** How many keys the phrase has. */
  count: number
  /** Watch and Together only: the keys of the phrase, in order. */
  guide?: string[]
  /** Watch only: the keys in words. */
  why?: string
}

export interface InstrumentLesson {
  lesson_id: string
  level: 'K' | '3' | '6' | '9'
  focus: string
  watch: InstrumentTask
  together: InstrumentTask[]
  your_turn: InstrumentTask[]
  your_turn_tries: number
}

export interface InstrumentAnswerResult {
  understood: boolean
  correct: boolean
  recorded?: boolean
  practice_only?: boolean
  tries_left?: number
  reveal?: { keys: string[]; why: string }
}

export interface InstrumentPracticeTransport {
  load: () => Promise<InstrumentLesson>
  answer: (lessonId: string, phase: 'together' | 'your_turn', index: number, keys: string[]) => Promise<InstrumentAnswerResult>
}
