/**
 * The demo's diagnostic preview keeps one accurate limit on screen: it covers
 * this session only and records nothing across sessions (owner review of
 * #954, 2026-11-29). The 2026-11-29 copy sweep removed status wording about
 * Bede itself; this sentence is a fact about the demo's data handling and must
 * stay, so this test fails if it is removed or reworded away.
 */
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

const { fetchDiagnosticSummary } = vi.hoisted(() => ({ fetchDiagnosticSummary: vi.fn() }))

vi.mock('./api', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./api')>()
  return { ...actual, fetchDiagnosticSummary }
})

import { DiagnosticViewScreen } from './App'

afterEach(cleanup)

const summary = (evidence_count: number) => ({
  student_name: 'Example learner', subject_area: 'mathematics', evidence_count,
  calibration: evidence_count < 3, domains: [], gaps: [], next_steps: [],
  updated_at: '2026-11-29T00:00:00Z',
})

describe('demo diagnostic preview', () => {
  it.each([1, 8])('states that it covers this session only (%i observations)', async (count) => {
    fetchDiagnosticSummary.mockResolvedValue(summary(count))
    render(<DiagnosticViewScreen token="t" onBack={() => {}} onSessionInvalid={() => {}} />)
    expect(await screen.findByText('Session preview only. Progress across sessions is not recorded here.')).toBeTruthy()
  })
})
