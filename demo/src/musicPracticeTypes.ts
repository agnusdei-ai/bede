// Wire types for the grades 3-12 Music Practice round
// (homeschool-api/services/music_practice.py, routers/music_practice.py).
// Every word is the server's, in the session's language; every answer is
// checked by the server. Only "Watch" carries its answer and the reason.
// A figure is geometry the screen draws (a position, a marked key, note
// shapes); it never carries a letter name, a count or a verdict.

export interface MusicChoice {
  id: string
  words: string
}

export type NoteValue =
  | 'whole' | 'dotted_half' | 'half' | 'dotted_quarter' | 'quarter' | 'eighth' | 'sixteenth'

export interface RhythmItem {
  value: NoteValue
  rest: boolean
  /** The empty space a bar-completing question leaves for the missing note. */
  missing: boolean
}

export type MusicFigure =
  | { type: 'rhythm'; time: string | null; items: RhythmItem[] }
  | { type: 'staff'; clef: 'treble' | 'bass'; position: number }
  | { type: 'keyboard'; marked: number }
  | { type: 'sections'; letters: string[] }

export interface MusicTask {
  kind: string
  lines: string[]
  question: string
  figure: MusicFigure | null
  choices: MusicChoice[]
  /** Watch only: the right choice id and why it is right. */
  answer?: string
  why?: string
}

export interface MusicLesson {
  lesson_id: string
  level: '3' | '6' | '9'
  focus: string
  watch: MusicTask
  together: MusicTask[]
  your_turn: MusicTask[]
  your_turn_tries: number
}

export interface MusicAnswerResult {
  understood: boolean
  correct: boolean
  recorded?: boolean
  practice_only?: boolean
  tries_left?: number
  reveal?: { choice: string; why: string }
}

export interface MusicPracticeTransport {
  load: () => Promise<MusicLesson>
  answer: (lessonId: string, phase: 'together' | 'your_turn', index: number, choice: string) => Promise<MusicAnswerResult>
}
