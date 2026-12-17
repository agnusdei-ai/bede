// Wire types for Map Practice, K-12 (homeschool-api/services/map_practice.py).
// Shared, byte for byte, with the public demo's copy (demo/src/k2PracticeParity.test.ts).

export type MapCell = [number, number]

/** A scale bar (grades 3-8) or a ratio scale and the size of a square (grades 9-12). */
export type MapScale = { per_square: number; unit: string } | { ratio: number; square_cm: number }

export interface MapScene {
  cols: number
  rows: number
  style: 'picture' | 'map'
  items: { symbol: string; col: number; row: number }[]
  water: MapCell[]
  path: MapCell[]
  compass: 'none' | 'north_only' | 'labeled' | 'eight'
  grid_labels: boolean
  key: boolean
  /** Grades 6-8: numbers along the columns (eastings) and rows (northings). */
  col_labels?: string[]
  row_labels?: string[]
  /** Grades 6-12: each column's longitude and each row's latitude, east and north positive. */
  lon_lines?: number[]
  lat_lines?: number[]
  scale?: MapScale
}

export interface MapTask {
  phase?: 'together' | 'your_turn'
  index?: number
  scene: MapScene
  prompt: { key: string; args: Record<string, string | number | number[]> }
  answer_kind: 'tap' | 'choice' | 'scene_choice'
  choices?: string[]
  options?: MapScene[]
  side_view?: string[]
  marked?: MapCell
  guide_cells?: MapCell[]
}

export interface MapReveal { cell?: MapCell; choice?: string }

export interface MapLesson {
  lesson_id: string
  level: 'K' | '1' | '2' | '3' | '6' | '9'
  skill: string
  your_turn_tries: number
  watch: MapTask & { answer: MapReveal }
  together: MapTask[]
  your_turn: MapTask[]
}

export interface MapAnswerResult {
  understood: boolean
  correct: boolean
  tries_left?: number
  reveal?: MapReveal
  recorded?: boolean
  practice_only?: boolean
}

export type MapAnswer = { cell: MapCell } | { choice: string }

/** Where a round comes from and where its answers go: the household API, or
 * the public demo's temporary, unrecorded rounds. */
export interface MapPracticeTransport {
  load: () => Promise<MapLesson>
  answer: (lessonId: string, phase: 'together' | 'your_turn', index: number, answer: MapAnswer) => Promise<MapAnswerResult>
}
