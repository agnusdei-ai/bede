// The household app's Sound Time, Letter Time and Map Practice transports:
// the signed-in learner's own rounds through the household API, which records
// progress. The public demo supplies its own temporary, unrecorded transports
// instead.
import {
  answerEarTask, answerInstrumentTask, answerLogicTask, answerMapTask, answerMusicTask, answerPhonicsTask, answerSpellingTask, fetchHandwritingLesson,
  fetchEarLesson, fetchInstrumentLesson, fetchLogicLesson, fetchMapLesson, fetchMusicLesson, fetchPhonicsLesson, fetchSpellingLesson, finishEarRound, finishHandwritingRound,
} from './api'
import type { LogicPracticeTransport } from './logicPracticeTypes'
import type { MusicPracticeTransport } from './musicPracticeTypes'
import type { InstrumentPracticeTransport } from './instrumentPracticeTypes'
import type { EarTrainingTransport } from './earTrainingTypes'
import type { HandwritingPracticeTransport } from './k2HandwritingTypes'
import type { PhonicsPracticeTransport } from './k2PhonicsTypes'
import type { SpellingPracticeTransport } from './k2SpellingTypes'
import type { MapPracticeTransport } from './mapPracticeTypes'

export function phonicsTransport(token: string, studentName: string): PhonicsPracticeTransport {
  return {
    load: (audio) => fetchPhonicsLesson(token, studentName, audio),
    answer: (lessonId, phase, index, choice) => answerPhonicsTask(token, studentName, lessonId, phase, index, { choice }),
  }
}

/** Sound Time's spelling step: tile positions out, never letters or speech. */
export function spellingTransport(token: string, studentName: string): SpellingPracticeTransport {
  return {
    load: () => fetchSpellingLesson(token, studentName),
    answer: (lessonId, phase, index, tiles) => answerSpellingTask(token, studentName, lessonId, phase, index, tiles),
  }
}

/** Letter Time: a lesson in, and "this round was finished" out. Nothing the
 * child writes is ever sent. */
export function handwritingTransport(token: string, studentName: string): HandwritingPracticeTransport {
  return {
    load: (audio) => fetchHandwritingLesson(token, studentName, audio),
    finish: (lessonId, written) => finishHandwritingRound(token, studentName, lessonId, written),
  }
}

/** Reasoning Practice, grades 3-12: a lesson in, one tapped choice out. */
export function logicTransport(token: string, studentName: string): LogicPracticeTransport {
  return {
    load: () => fetchLogicLesson(token, studentName),
    answer: (lessonId, phase, index, choice) => answerLogicTask(token, studentName, lessonId, phase, index, choice),
  }
}

/** Music Practice, grades 3-12: a lesson in, one tapped choice out. */
export function musicTransport(token: string, studentName: string): MusicPracticeTransport {
  return {
    load: () => fetchMusicLesson(token, studentName),
    answer: (lessonId, phase, index, choice) => answerMusicTask(token, studentName, lessonId, phase, index, choice),
  }
}

/** Instrument Practice: a lesson in, the keys played out. */
export function instrumentTransport(token: string, studentName: string): InstrumentPracticeTransport {
  return {
    load: () => fetchInstrumentLesson(token, studentName),
    answer: (lessonId, phase, index, keys) => answerInstrumentTask(token, studentName, lessonId, phase, index, keys),
  }
}

/** Ear Training, grades 3-12: a lesson in, one tapped choice out, and a finished-round note. */
export function earTransport(token: string, studentName: string): EarTrainingTransport {
  return {
    load: () => fetchEarLesson(token, studentName),
    answer: (lessonId, phase, index, choice) => answerEarTask(token, studentName, lessonId, phase, index, choice),
    finish: async (lessonId) => { await finishEarRound(token, studentName, lessonId) },
  }
}

export function mapTransport(token: string, studentName: string): MapPracticeTransport {
  return {
    load: () => fetchMapLesson(token, studentName),
    answer: (lessonId, phase, index, answer) => answerMapTask(token, studentName, lessonId, phase, index, answer),
  }
}
