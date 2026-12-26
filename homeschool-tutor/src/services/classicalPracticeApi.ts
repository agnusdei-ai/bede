/**
 * Latin and Greek practice rounds: the client half of
 * homeschool-api/routers/classical_practice.py. The server builds every
 * question from the fixed Latin and Greek texts and checks every answer;
 * nothing a student taps is kept, and nothing here reaches an AI provider.
 */
import { jsonCaller, who } from './jsonCaller'

import type { ClassicalAnswerResult, ClassicalLanguage, ClassicalLesson, ClassicalPracticeTransport } from './classicalPracticeTypes'

export * from './classicalPracticeTypes'

const call = jsonCaller('/api/classical-practice', 'Classical practice')

export function classicalTransport(token: string, student: string, language: ClassicalLanguage): ClassicalPracticeTransport {
  return {
    load: () => call<ClassicalLesson>(token, `/${who(student)}/${language}/lesson`),
    answer: (lessonId, phase, index, choice) => call<ClassicalAnswerResult>(
      token, `/${who(student)}/${language}/lessons/${encodeURIComponent(lessonId)}/answers`,
      { method: 'POST', body: JSON.stringify({ phase, index, choice }) },
    ),
  }
}
