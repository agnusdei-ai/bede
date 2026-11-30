// Wire types for K-2 Letter Time (homeschool-api/services/k2_practice/handwriting.py,
// docs/K2_PRACTICE.md §5.2). Nothing the child writes is ever sent anywhere:
// the only request after a lesson says the round was finished.

import type { HandwritingScript } from '../types'

/** What the pen does in one move. Each has a spoken phrase (k2Handwriting.move.*). */
export type HandwritingMove =
  | 'down' | 'up' | 'across' | 'across_back'
  | 'slant_down_left' | 'slant_down_right' | 'slant_up_right'
  | 'around_left' | 'around_right' | 'hook_left' | 'flick' | 'dot'

/** Where a stroke starts, in the words a child is taught (k2Handwriting.start.*). */
export type HandwritingStartZone =
  | 'top' | 'below_top' | 'top_gap' | 'middle' | 'below_middle' | 'middle_gap' | 'base' | 'below_base'

export interface HandwritingStroke {
  /** The whole stroke as an SVG path, in the lesson's units (lines at 0, 50, 100, 150). */
  d: string
  start: [number, number]
  /** The direction the pen sets off in, as a unit vector, for the arrow. */
  heading: [number, number]
  say: { start: HandwritingStartZone; moves: HandwritingMove[] }
}

export interface HandwritingGlyph {
  char: string
  /** Where this letter sits, left to right, in the item. */
  x: number
  advance: number
  strokes: HandwritingStroke[]
}

export interface HandwritingItem {
  phase?: 'together' | 'your_turn'
  index?: number
  text: string
  prompt: { key: 'letter' | 'capital' | 'numeral' | 'letters' | 'word' | 'words'; args: { text: string } }
  glyphs: HandwritingGlyph[]
  /** The SVG viewBox for this item: left, top, width, height. */
  view: [number, number, number, number]
}

export interface HandwritingLesson {
  lesson_id: string
  area: 'handwriting'
  level: 'K' | '1' | '2'
  script: HandwritingScript
  lines: { top: number; middle: number; base: number; descender: number }
  watch: HandwritingItem
  together: HandwritingItem[]
  your_turn: HandwritingItem[]
}

export interface HandwritingDoneResult {
  recorded: boolean
  practice_only?: boolean
}

/** Where a round comes from, and the one thing it reports: that it was finished. */
export interface HandwritingPracticeTransport {
  load: (audio: boolean) => Promise<HandwritingLesson>
  finish: (lessonId: string, written: number) => Promise<HandwritingDoneResult>
}
