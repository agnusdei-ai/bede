import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  fetchQuizOptions: vi.fn(),
  generateQuiz: vi.fn(),
  fetchEducatorQuizOptions: vi.fn(),
  generateEducatorQuiz: vi.fn(),
}))
vi.mock('../services/api', async (importOriginal) => {
  const original = await importOriginal<typeof import('../services/api')>()
  return { ...original, ...mocks }
})
const printed = vi.hoisted(() => ({ sheets: [] as unknown[], html: [] as string[] }))
vi.mock('../utils/printDocument', async (importOriginal) => {
  const original = await importOriginal<typeof import('../utils/printDocument')>()
  return {
    ...original,
    // The real page builder, without opening a print dialog. What the button
    // passes is what this records, so these tests check the call site.
    printSheet: async (sheet: Parameters<typeof original.buildPrintHtml>[0]) => {
      printed.sheets.push(sheet)
      printed.html.push(original.buildPrintHtml(sheet))
      return true
    },
  }
})

import i18n from '../i18n'
import QuizBuilder from './QuizBuilder'
import type { GeneratedQuiz, QuizOptions } from '../services/api'

afterEach(cleanup)

const options = (route: QuizOptions['route']): QuizOptions => ({
  subjects: [{ id: 'science', display_name: 'Science' }],
  grades: ['K', '1', '2', '3', '4', '5', '6', '7', '8'],
  kinds: ['ad_hoc', 'quiz', 'unit_test', 'midterm', 'final', 'prep_exam'],
  levels: ['review', 'on_level', 'challenge'],
  max_questions: 50,
  route,
})

const quiz: GeneratedQuiz = {
  title: 'Plants quiz', subject: 'science', grade: '4', kind: 'midterm', level: 'on_level',
  coverage: ['photosynthesis'], est_minutes: 3,
  questions: [
    { number: 1, type: 'short_answer', topic: 'plants', prompt: 'What do leaves need to make food?', options: [], answer: 'sunlight', answer_check: 'verify', second_answer: 'light' },
    { number: 3, type: 'short_answer', topic: 'plants', prompt: 'What gas do plants take in?', options: [], answer: 'carbon dioxide', answer_check: 'checked' },
    { number: 2, type: 'computation', topic: 'measurement', prompt: '12 × 3 =', options: [], answer: '36', answer_check: 'computed', explanation: 'Add the tens, then the ones.' },
  ],
}

describe('QuizBuilder', () => {
  beforeEach(async () => {
    vi.clearAllMocks()
    printed.sheets.length = 0
    printed.html.length = 0
    await i18n.changeLanguage('en')
    mocks.generateQuiz.mockResolvedValue({ quiz, report: { answers_recomputed: 0, dropped: 0, short_by: 0 } })
  })

  it('drafts for this student with the chosen grade and type, and prints the quiz without answers', async () => {
    mocks.fetchQuizOptions.mockResolvedValue(options({ local_available: true, cloud_provider: null }))
    const written = printed.html

    render(<QuizBuilder token="t" studentName="Ava" />)
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    fireEvent.change(await screen.findByLabelText('Type'), { target: { value: 'midterm' } })
    fireEvent.change(screen.getByLabelText('Grade'), { target: { value: '4' } })
    fireEvent.change(screen.getByLabelText('What to cover'), { target: { value: 'plants' } })
    fireEvent.click(screen.getByRole('button', { name: 'Draft quiz' }))

    await waitFor(() => expect(mocks.generateQuiz).toHaveBeenCalledWith('t', 'Ava', expect.objectContaining({
      subject: 'science', grade: '4', kind: 'midterm', focus: 'plants',
    })))
    // The answers stay hidden until the key is asked for.
    expect(await screen.findByRole('button', { name: 'Show answer key' })).toBeTruthy()
    expect(screen.queryByText('Worked out')).toBeNull()
    expect(screen.queryByLabelText(/^Answer for/)).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Show answer key' }))
    expect(await screen.findByText('Worked out')).toBeTruthy()
    expect(screen.getByText('Why: Add the tens, then the ones.')).toBeTruthy()
    expect(screen.getByText('Check')).toBeTruthy()
    expect(screen.getByText('Double-checked')).toBeTruthy()
    expect(screen.getByText('A second check said: light')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: 'Print quiz' }))
    await waitFor(() => expect(written).toHaveLength(1))
    expect(written[0]).toContain('What do leaves need to make food?')
    expect(written[0]).toContain('Name')
    expect(written[0]).not.toContain('sunlight')

    // Only the questions the parent kept are printed.
    fireEvent.click(screen.getByRole('checkbox', { name: 'Include question 3' }))
    fireEvent.click(screen.getByRole('button', { name: 'Print answer key' }))
    await waitFor(() => expect(written).toHaveLength(2))
    expect(written[1]).toContain('sunlight')
    expect(written[1]).toContain('Plants quiz: answer key')
    expect(written[1]).not.toContain('What gas do plants take in?')
    expect(printed.sheets[1]).toMatchObject({ copies: ['key'] })
  })

  it('draws a picture question on screen and in the printed quiz', async () => {
    mocks.fetchQuizOptions.mockResolvedValue(options({ local_available: true, cloud_provider: null }))
    mocks.generateQuiz.mockResolvedValue({ quiz: { ...quiz, questions: [{
      number: 1, type: 'short_answer', topic: 'fractions', prompt: 'What fraction of the bar is shaded?', options: [],
      answer: '3/4', answer_check: 'computed', diagram: { kind: 'fraction_bar', parts: 4, shaded: 3 },
    }] }, report: { answers_recomputed: 0, dropped: 0, short_by: 0 } })
    const written = printed.html
    render(<QuizBuilder token="t" studentName="Ava" />)
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    fireEvent.change(await screen.findByLabelText('What to cover'), { target: { value: 'fractions' } })
    fireEvent.click(screen.getByRole('button', { name: 'Draft quiz' }))
    expect(await screen.findByRole('img', { name: /A bar in 4 equal parts, 3 of them shaded/ })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Print quiz' }))
    await waitFor(() => expect(written).toHaveLength(1))
    expect(written[0]).toContain('<svg')
    expect((written[0].match(/<rect/g) ?? []).length).toBe(4)
    expect(written[0]).not.toContain('3/4')
  })

  it('drafts from typed text on the cloud provider when photo reading is off', async () => {
    mocks.fetchQuizOptions.mockResolvedValue(options({ local_available: false, cloud_provider: null, draft_provider: 'OpenAI' }))
    render(<QuizBuilder token="t" studentName="Ava" />)
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    fireEvent.change(await screen.findByLabelText('What to cover'), { target: { value: 'plants' } })
    expect(screen.getByText(/Photo reading is off on this installation/)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Draft quiz' })).toHaveProperty('disabled', true)
    fireEvent.click(screen.getByRole('checkbox'))
    fireEvent.click(screen.getByRole('button', { name: 'Draft quiz' }))
    await waitFor(() => expect(mocks.generateQuiz).toHaveBeenCalledWith('t', 'Ava', expect.objectContaining({ cloud_consent: true })))
  })

  it('needs the consent tick before a cloud provider drafts anything', async () => {
    mocks.fetchQuizOptions.mockResolvedValue(options({ local_available: false, cloud_provider: 'OpenAI', draft_provider: 'OpenAI' }))
    render(<QuizBuilder token="t" studentName="Ava" />)
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    fireEvent.change(await screen.findByLabelText('What to cover'), { target: { value: 'plants' } })
    expect(screen.getByRole('button', { name: 'Draft quiz' })).toHaveProperty('disabled', true)
    fireEvent.click(screen.getByRole('checkbox'))
    fireEvent.click(screen.getByRole('button', { name: 'Draft quiz' }))
    await waitFor(() => expect(mocks.generateQuiz).toHaveBeenCalledWith('t', 'Ava', expect.objectContaining({ cloud_consent: true })))
  })

  it('a teacher drafts for a class through the teacher route, with no student and no cloud', async () => {
    mocks.fetchEducatorQuizOptions.mockResolvedValue(options({ local_available: true, cloud_provider: null }))
    mocks.generateEducatorQuiz.mockResolvedValue({ quiz, report: { answers_recomputed: 0, dropped: 0, short_by: 0 } })
    render(<QuizBuilder token="t" audience="educator" />)
    expect(screen.getByText(/on the school’s own AI model/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    fireEvent.change(await screen.findByLabelText('What to cover'), { target: { value: 'plants' } })
    fireEvent.click(screen.getByRole('button', { name: 'Draft quiz' }))
    await waitFor(() => expect(mocks.generateEducatorQuiz).toHaveBeenCalledWith('t', expect.objectContaining({ focus: 'plants', cloud_consent: false })))
    expect(mocks.generateQuiz).not.toHaveBeenCalled()
    expect(mocks.fetchQuizOptions).not.toHaveBeenCalled()
  })

  it('tells a teacher plainly when the school has no local model', async () => {
    mocks.fetchEducatorQuizOptions.mockResolvedValue(options({ local_available: false, cloud_provider: null }))
    render(<QuizBuilder token="t" audience="educator" />)
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    expect(await screen.findByText(/none is set up here/)).toBeTruthy()
  })

  it('starts the drafted quiz on this device, answers hidden until each is answered', async () => {
    mocks.fetchQuizOptions.mockResolvedValue(options({ local_available: true, cloud_provider: null }))
    render(<QuizBuilder token="t" studentName="Ava" />)
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    fireEvent.change(await screen.findByLabelText('What to cover'), { target: { value: 'plants' } })
    fireEvent.click(screen.getByRole('button', { name: 'Draft quiz' }))
    fireEvent.click(await screen.findByRole('button', { name: 'Start quiz' }))
    expect(await screen.findByText('Question 1 of 3')).toBeTruthy()
    expect(screen.queryByText(/The answer is/)).toBeNull()
    expect(screen.queryByText('Why: Add the tens, then the ones.')).toBeNull()
  })

  it('every quiz string exists in Spanish too', () => {
    const en = i18n.getResourceBundle('en', 'translation').quizBuilder
    const es = i18n.getResourceBundle('es', 'translation').quizBuilder
    const keys = (o: object, p = ''): string[] => Object.entries(o).flatMap(([k, v]) =>
      typeof v === 'object' ? keys(v, `${p}${k}.`) : [`${p}${k}`])
    expect(keys(es).sort()).toEqual(keys(en).sort())
  })
})

describe('adding pages one pick at a time', () => {
  const pg = (name: string, bytes = 4) => new File([new Uint8Array(bytes)], name, { type: 'image/png' })
  const sized = (name: string, size: number) => Object.defineProperty(pg(name), 'size', { value: size })
  async function open() {
    mocks.fetchQuizOptions.mockResolvedValue(options({ local_available: true, cloud_provider: null }))
    render(<QuizBuilder token="t" studentName="Ava" />)
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    return await screen.findByLabelText(/Or add photos/) as HTMLInputElement
  }

  it('keeps the first page when a second is picked separately', async () => {
    const input = await open()
    fireEvent.change(input, { target: { files: [pg('a.png')] } })
    fireEvent.change(input, { target: { files: [pg('b.png')] } })
    expect(screen.getByText('2 of 20 pages added')).toBeTruthy()
    expect(screen.getByText('a.png')).toBeTruthy()
    expect(screen.getByText('b.png')).toBeTruthy()
    // The same page picked again is kept once.
    const again = new File([new Uint8Array(4)], 'b.png', { type: 'image/png', lastModified: 5 })
    fireEvent.change(input, { target: { files: [again] } })
    fireEvent.change(input, { target: { files: [new File([new Uint8Array(4)], 'b.png', { type: 'image/png', lastModified: 5 })] } })
    expect(screen.getByText('3 of 20 pages added')).toBeTruthy()
  })

  it('stops at 20 pages and says so in plain words', async () => {
    const input = await open()
    fireEvent.change(input, { target: { files: Array.from({ length: 20 }, (_, i) => pg(`p${i}.png`)) } })
    expect(screen.getByText('20 of 20 pages added')).toBeTruthy()
    fireEvent.change(input, { target: { files: [pg('extra.png')] } })
    expect(screen.getByText('20 of 20 pages added')).toBeTruthy()
    expect(screen.queryByText('extra.png')).toBeNull()
    expect(screen.getByText(/You can add up to 20 pages at a time/)).toBeTruthy()
  })

  it('removes one page, or all of them', async () => {
    const input = await open()
    fireEvent.change(input, { target: { files: [pg('a.png'), pg('b.png')] } })
    fireEvent.click(screen.getByRole('button', { name: 'Remove a.png' }))
    expect(screen.getByText('1 of 20 pages added')).toBeTruthy()
    expect(screen.queryByText('a.png')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Remove all pages' }))
    expect(screen.queryByText(/of 20 pages added/)).toBeNull()
    expect(screen.queryByRole('button', { name: 'Remove all pages' })).toBeNull()
  })

  it('keeps the earlier pages when a new one breaks a size limit', async () => {
    const input = await open()
    fireEvent.change(input, { target: { files: [pg('a.png')] } })
    fireEvent.change(input, { target: { files: [sized('huge.png', 26 * 1024 * 1024)] } })
    expect(screen.getByText(/larger than 25 MB/)).toBeTruthy()
    expect(screen.getByText('1 of 20 pages added')).toBeTruthy()
    expect(screen.getByText('a.png')).toBeTruthy()
  })
})
