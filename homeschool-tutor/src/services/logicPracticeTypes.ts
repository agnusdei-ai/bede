// Wire types for the grades 3-12 logic practice round
// (homeschool-api/services/logic_practice.py, routers/logic_practice.py).
// Every word is the server's, in the session's language; every answer is
// checked by the server. Only "Watch" carries its answer and the reason.

export interface LogicChoice {
  id: string
  words: string
}

export interface LogicTask {
  kind: 'move' | 'validity' | 'validity_truth' | 'fallacy' | 'summa_order'
  /** The statement, or the premises and then the conclusion. */
  lines: string[]
  question: string
  choices: LogicChoice[]
  /** Watch only: the right choice id and why it is right. */
  answer?: string
  why?: string
}

export interface LogicLesson {
  lesson_id: string
  level: 'informal' | 'formal'
  focus: string
  watch: LogicTask
  together: LogicTask[]
  your_turn: LogicTask[]
  your_turn_tries: number
}

export interface LogicAnswerResult {
  understood: boolean
  correct: boolean
  recorded?: boolean
  practice_only?: boolean
  tries_left?: number
  reveal?: { choice: string; why: string }
}

export interface LogicPracticeTransport {
  load: () => Promise<LogicLesson>
  answer: (lessonId: string, phase: 'together' | 'your_turn', index: number, choice: string) => Promise<LogicAnswerResult>
}
