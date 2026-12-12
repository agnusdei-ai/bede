// Wire types for the grades 3-12 Ear Training round
// (homeschool-api/services/ear_training.py, routers/ear_training.py).
// The server sends NOTE NAMES and lengths; the browser makes the tones
// (utils/toneEngine.ts). Every word is the server's, in the session's
// language. Only "Watch" carries its answer and the reason. Nothing here
// carries a count of right answers: a listening round is never scored.
import type { MusicChoice, RhythmItem } from './musicPracticeTypes'

export interface EarTone {
  /** A note name such as "C4" (middle C). */
  note: string
  ms: number
  /** The quiet after this tone before the next; 0 on the last one. */
  gap_ms: number
}

/** The same question as a drawing, for a device with no sound or a child who would rather read it. */
export type EarFigure =
  | { type: 'notes'; clef: 'treble'; positions: number[] }
  | { type: 'rhythm'; time: null; items: RhythmItem[] }

export interface EarTask {
  kind: string
  lines: string[]
  question: string
  tones: EarTone[]
  written: { question: string; figure: EarFigure }
  choices: MusicChoice[]
  /** Watch only. */
  answer?: string
  why?: string
}

export interface EarLesson {
  lesson_id: string
  level: '3' | '6' | '9'
  watch: EarTask
  together: EarTask[]
  your_turn: EarTask[]
  your_turn_tries: number
}

export interface EarAnswerResult {
  understood: boolean
  correct: boolean
  tries_left?: number
  reveal?: { choice: string; why: string }
}

export interface EarTrainingTransport {
  load: () => Promise<EarLesson>
  answer: (lessonId: string, phase: 'together' | 'your_turn', index: number, choice: string) => Promise<EarAnswerResult>
  /** The round was walked to its end. Says nothing about any answer. */
  finish: (lessonId: string) => Promise<void>
}
