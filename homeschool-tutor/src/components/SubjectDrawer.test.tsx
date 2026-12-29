import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

import '../i18n'
import type { SessionConfig, Subject } from '../types'
import SubjectDrawer from './SubjectDrawer'

const subjects: Subject[] = ['morning_time', 'mathematics', 'history']
const onNext = vi.fn()

function show(currentSubject: Subject, completed: Subject[]) {
  render(<SubjectDrawer open subjects={subjects} currentSubject={currentSubject} completed={completed}
    config={{} as SessionConfig} onNext={onNext} onClose={() => {}} />)
}

afterEach(cleanup)

it('offers the next subject on the last one while an earlier one is still open', () => {
  show('history', ['morning_time'])
  fireEvent.click(screen.getByText('Next Subject'))
  expect(onNext).toHaveBeenCalled()
})

it('does not offer one when only the last subject is left', () => {
  show('history', ['morning_time', 'mathematics'])
  expect(screen.queryByText('Next Subject')).toBeNull()
})

it('says the day is finished when every subject is done', () => {
  show('history', subjects)
  expect(screen.queryByText('Next Subject')).toBeNull()
  expect(screen.getByText('All subjects complete for today')).toBeTruthy()
})
