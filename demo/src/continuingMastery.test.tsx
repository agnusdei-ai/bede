/**
 * Continuing Mastery now lives in the subject picker (owner choice
 * 2026-11-29): the floating card covered the conversation. A subject reads
 * "in progress" only when it is one of the five with a tracked mastery
 * outcome (MASTERY_SUBJECTS) and the child actually said something there.
 * Morning Time does not constitute mastery and the faith subjects are never
 * scored, so neither ever shows it. The rest of the top bar sits in a
 * labelled More menu.
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it } from 'vitest'

import './i18n'
import i18n from './i18n'
import en from './i18n/locales/en.json'
import MoreMenu from './MoreMenu'
import { inProgressSubjects, recordExchange, subjectOptionLabel, type SubjectExchanges } from './App'
import { MASTERY_SUBJECTS, type Subject } from './api'

afterEach(cleanup)

const ALL: Subject[] = [
  'morning_time', 'living_books', 'mathematics', 'nature_study', 'history',
  'language_arts', 'science', 'art_music', 'saints', 'scripture',
  'latin', 'greek', 'logic', 'free_study',
]
const spoke = (updatedAt: number) => ({ bedeText: 'x', updatedAt, childSpoke: true })
const src = readFileSync(join(__dirname, 'App.tsx'), 'utf8')

describe('which subjects are in progress', () => {
  it('only the five mastery subjects, even when the child spoke in every subject', () => {
    const every = Object.fromEntries(ALL.map((s, i) => [s, spoke(i)])) as SubjectExchanges
    expect(new Set(inProgressSubjects(ALL, every))).toEqual(new Set(MASTERY_SUBJECTS))
  })

  it('never Morning Time, the faith subjects or Free Study', () => {
    const ex = { morning_time: spoke(1), saints: spoke(2), scripture: spoke(3), free_study: spoke(4), history: spoke(5) }
    expect(inProgressSubjects(ALL, ex)).toEqual([])
  })

  it('not a subject where only Bede has spoken', () => {
    const ex: SubjectExchanges = { mathematics: { bedeText: 'Welcome!', updatedAt: 1 }, science: spoke(2) }
    expect(inProgressSubjects(ALL, ex)).toEqual(['science'])
  })

  it('records the child speaking, and a later greeting or nudge does not erase it', () => {
    let s = recordExchange({}, 'mathematics', '[START]', 'Welcome!', 1)
    expect(s.mathematics?.childSpoke).toBe(false)
    s = recordExchange(s, 'mathematics', 'Seven', 'Good.', 2)
    s = recordExchange(s, 'mathematics', '[CONTINUE]', 'Still thinking?', 3)
    expect(s.mathematics).toMatchObject({ childSpoke: true, childText: undefined })
  })
})

describe('the subject picker', () => {
  it('marks a subject in progress by name, in both languages', async () => {
    expect(subjectOptionLabel(i18n.t, 'mathematics', true)).toBe('Mathematics · in progress')
    expect(subjectOptionLabel(i18n.t, 'mathematics', false)).toBe('Mathematics')
    await i18n.changeLanguage('es')
    expect(subjectOptionLabel(i18n.t, 'mathematics', true)).toMatch(/· en curso$/)
    await i18n.changeLanguage('en')
  })

  it('is what the top bar uses, and the floating card is gone', () => {
    expect(src).toContain('const inProgress = inProgressSubjects(activeSubjects, subjectLastExchange)')
    expect(src).toContain('subjectOptionLabel(t, s, inProgress.includes(s) && s !== subject)')
    expect(src).not.toContain('ContinuingMasteryCard')
    expect(src.match(/setSubjectLastExchange\(/g)).toHaveLength(1)
  })
})

describe('the More menu', () => {
  it('is a labelled button that opens on click and closes with Escape', () => {
    render(<MoreMenu label={en.header.more}>{() => <button type="button">Feedback</button>}</MoreMenu>)
    const more = screen.getByRole('button', { name: en.header.more })
    expect(screen.queryByText('Feedback')).toBeNull()
    fireEvent.mouseEnter(more)
    expect(screen.queryByText('Feedback')).toBeNull()
    fireEvent.click(more)
    expect(screen.getByText('Feedback')).toBeTruthy()
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByText('Feedback')).toBeNull()
  })

  it('closes when one of its items asks it to', () => {
    render(<MoreMenu label={en.header.more}>{(close) => <button type="button" onClick={close}>Ask Bede</button>}</MoreMenu>)
    fireEvent.click(screen.getByRole('button', { name: en.header.more }))
    fireEvent.click(screen.getByText('Ask Bede'))
    expect(screen.queryByText('Ask Bede')).toBeNull()
  })
})
