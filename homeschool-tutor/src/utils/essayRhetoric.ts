/**
 * Essay Studio's per-student stage line (docs/ESSAY_STUDIO.md, "Exercises"):
 * `essay_rhetoric_from_grade` is the grade at which the rhetoric stage
 * begins. Allowed 6-12, default 9. Schools draw this line differently, so it
 * is a family setting with a conservative default, not a fixed rule.
 */
export const ESSAY_RHETORIC_GRADES = [6, 7, 8, 9, 10, 11, 12] as const
export const DEFAULT_ESSAY_RHETORIC_FROM_GRADE = 9

/** Clean, never reject: anything outside 6-12 becomes the default. */
export function cleanEssayRhetoricGrade(value: unknown): number {
  const n = typeof value === 'number' ? value : Number(value)
  return Number.isInteger(n) && n >= 6 && n <= 12 ? n : DEFAULT_ESSAY_RHETORIC_FROM_GRADE
}

/** Essay Studio is for grades 6-12 only. */
export function isEssayStudioGrade(grade: string | undefined | null): boolean {
  const n = Number(grade)
  return Number.isInteger(n) && n >= 6 && n <= 12
}

/** Grades 3-5: Essay Studio waits for the parent's readiness confirmation. */
export function isEssayGrammarGrade(grade: string | undefined | null): boolean {
  const n = Number(grade)
  return Number.isInteger(n) && n >= 3 && n <= 5
}

/** Grades 3-12: every grade Essay Studio serves (3-5 once a parent marks the
 * child ready, 6-12 always), so where a parent reviews and approves it. */
export function hasEssayStudio(grade: string | undefined | null): boolean {
  return isEssayGrammarGrade(grade) || isEssayStudioGrade(grade)
}
