import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

const mocks = vi.hoisted(() => ({
  fetchPracticePacks: vi.fn(),
  fetchReadingRoute: vi.fn(),
  readPracticePhotos: vi.fn(),
  confirmPracticeReading: vi.fn(),
  planPractice: vi.fn(),
  approvePracticeSet: vi.fn(),
  discardPracticeSet: vi.fn(),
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
import PracticeCoach, { PRACTICE_ACCEPT, flaggedCount, teacherCount } from './PracticeCoach'
import { toBase64Payload } from '../utils/fileBase64'
import type { GradedAssessment } from '../services/api'

const assessment: GradedAssessment = {
  subject: 'latin',
  sections: [
    {
      label: 'Part 1', instructions: 'Answer in complete Latin sentences.', required_format: 'complete_sentence',
      word_bank: ['avis', 'anas', 'natat', 'est'],
      items: [
        { number: 5, prompt: 'Quid est?', stimulus: 'picture: duck on water', student_response: 'avis',
          teacher_mark: 'incorrect', teacher_correction: 'anas', confidence: 0.93 },
        { number: 6, prompt: 'Quid agit?', student_response: 'natat', teacher_mark: 'correct', confidence: 0.9 },
      ],
    },
    {
      label: 'Part 2', instructions: '', required_format: 'single_word', word_bank: ['vīta'],
      items: [
        { number: 4, prompt: '… est ___.', student_response: 'vīta', teacher_mark: 'correct',
          confidence: 0.7, ask_parent: 'The macron on the i is unclear' },
      ],
    },
    {
      label: 'Part 3', instructions: '', required_format: 'color_fill', word_bank: [],
      items: [{ number: 1, prompt: 'Alba', student_response: 'uncolored', teacher_mark: 'correct', confidence: 0.9 }],
    },
  ],
}

const plan = {
  summary: '3 of 4, by the teacher\'s marks. What to work on: Part 1 #5, wrote avis (bird) for anas (duck).',
  diagnosis: { errors: [
    { item_ref: 'Part 1 #5', category: 'latin.vocab.hypernym_substitution', evidence: 'wrote avis (bird) for anas (duck)', audience: 'parent_and_child' },
    { item_ref: 'Part 1', category: 'core.instruction.format', evidence: 'single words where sentences were asked', audience: 'parent_only' },
  ], strengths: [{ category: 'latin.colors', note: 'Matched every colour word to its colour' }], ask_parent: [] },
  practice_set: {
    targets: ['latin.vocab.hypernym_substitution'], mode: 'drill', est_minutes: 6,
    items: [
      { kind: 'drill', target: 'x', prompt: 'A duck flying. Quid est? Quid agit?', expected_answer: 'Anas est. Anas volat.', hint: '' },
      { kind: 'retrieval', target: 'x', prompt: 'A bird drinking. Quid est? Quid agit?', expected_answer: 'Avis est. Avis bibit.', hint: '' },
    ],
    parent_script: 'Say: is there a more exact word?', recheck_schedule: ['+3d', '+7d'],
  },
  set_id: 11, status: 'draft',
}

const png = () => new File([new Uint8Array([0x89, 0x50, 0x4e, 0x47])], 'page1.png', { type: 'image/png' })

beforeEach(() => {
  i18n.changeLanguage('en')
  mocks.fetchPracticePacks.mockResolvedValue([{ id: 'latin', display_name: 'Latin' }])
  mocks.fetchReadingRoute.mockResolvedValue({ local_available: true, cloud_provider: 'openai' })
  mocks.readPracticePhotos.mockResolvedValue({
    id: 7, status: 'needs_review', assessment, ask_parent: ['Part 2 #4'],
    teacher_mark_count: { correct: 3, total: 4, source: 'teacher_marks' },
  })
  mocks.confirmPracticeReading.mockResolvedValue({})
  mocks.planPractice.mockResolvedValue(plan)
  mocks.approvePracticeSet.mockResolvedValue({ id: 11, status: 'approved' })
  mocks.discardPracticeSet.mockResolvedValue({ id: 11, status: 'discarded' })
})

afterEach(() => {
  cleanup()
  vi.resetAllMocks()
})

async function openAndPick() {
  render(<PracticeCoach token="t" studentName="Alex" />)
  fireEvent.click(screen.getByRole('button', { name: 'Start' }))
  await screen.findByRole('option', { name: 'Latin' })
  fireEvent.change(screen.getByLabelText(/PDF of the graded pages/), { target: { files: [png()] } })
}

async function readQuiz() {
  await openAndPick()
  fireEvent.click(screen.getByRole('button', { name: 'Read the quiz' }))
  await screen.findByText('3 of 4, by the teacher\'s marks')
}

describe('helpers', () => {
  it('sends bare base64, the same shape the handwriting canvas sends', () => {
    expect(toBase64Payload('data:image/png;base64,iVBORw0KGgo=')).toBe('iVBORw0KGgo=')
    expect(toBase64Payload('iVBORw0KGgo=')).toBe('iVBORw0KGgo=')
  })

  it('counts the teacher\'s marks and the readings still to settle', () => {
    expect(teacherCount(assessment)).toEqual({ correct: 3, total: 4 })
    expect(flaggedCount(assessment)).toBe(1)
  })
})

describe('long uploads', () => {
  it('has no page limit: parts continue one saved reading, numbered across a PDF', async () => {
    mocks.readPracticePhotos.mockImplementation(async (_t: string, _s: string, body: { pages: unknown[] }) => ({
      id: 7, status: 'needs_review', assessment, ask_parent: [],
      teacher_mark_count: { correct: 3, total: 4, source: 'teacher_marks' },
      pages_read: body.pages.length + 4,  // the first file of each part is a five-page PDF
    }))
    render(<PracticeCoach token="t" studentName="Alex" />)
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    await screen.findByRole('option', { name: 'Latin' })
    const files = Array.from({ length: 8 }, (_, i) => new File([new Uint8Array([0x89, 0x50, 0x4e, 0x47])], `page${i}.png`, { type: 'image/png' }))
    fireEvent.change(screen.getByLabelText(/PDF of the graded pages/), { target: { files } })
    fireEvent.click(screen.getByRole('button', { name: 'Read the quiz' }))
    await waitFor(() => expect(mocks.readPracticePhotos).toHaveBeenCalledTimes(2))
    const [first, second] = mocks.readPracticePhotos.mock.calls.map((c) => c[2])
    expect(first).toMatchObject({ first_page: 1, continues_record: undefined })
    expect(first.pages).toHaveLength(6)
    expect(second).toMatchObject({ first_page: 11, continues_record: 7 })
    expect(second.pages).toHaveLength(2)
  })
})

describe('where the photos go', () => {
  it('reads on the local model without asking for cloud consent', async () => {
    await openAndPick()
    expect(screen.queryByRole('checkbox')).toBeNull()
    expect(screen.getByText(/running on this computer/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Read the quiz' }))
    await waitFor(() => expect(mocks.readPracticePhotos).toHaveBeenCalled())
    const body = mocks.readPracticePhotos.mock.calls[0][2]
    expect(body.cloud_consent).toBe(false)
    expect(body.pages[0].data).not.toMatch(/^data:/)
  })

  it('will not send pages to a cloud provider until the parent ticks consent', async () => {
    mocks.fetchReadingRoute.mockResolvedValue({ local_available: false, cloud_provider: 'openai' })
    await openAndPick()
    const read = screen.getByRole('button', { name: 'Read the quiz' }) as HTMLButtonElement
    expect(screen.getByText(/sent to OpenAI/)).toBeTruthy()  // a display name, not the provider id
    expect(screen.getByText(/OpenAI may keep the images for up to 30 days/)).toBeTruthy()
    expect(screen.getByText(/crop out a full name first/)).toBeTruthy()
    expect(read.disabled).toBe(true)
    fireEvent.click(read)
    expect(mocks.readPracticePhotos).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('checkbox'))
    fireEvent.click(read)
    await waitFor(() => expect(mocks.readPracticePhotos).toHaveBeenCalled())
    expect(mocks.readPracticePhotos.mock.calls[0][2].cloud_consent).toBe(true)
  })
})

describe('reviewing the reading', () => {
  it('tells the parent before confirming that the marks count toward progress', async () => {
    await readQuiz()
    const note = screen.getByText(/counts the teacher's marks toward your child's progress, once/)
    expect(note.textContent).toContain('counts for less than work done with Bede')
  })

  it('blocks planning until every unsure reading is confirmed, then sends the settled reading', async () => {
    await readQuiz()
    expect(screen.getByText('The macron on the i is unclear')).toBeTruthy()
    const confirm = screen.getByRole('button', { name: 'Confirm and plan practice' }) as HTMLButtonElement
    expect(confirm.disabled).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Looks right' }))
    expect(confirm.disabled).toBe(false)
    fireEvent.click(confirm)
    await screen.findByText(/Practice set \(about 6 minutes\)/)
    const sent: GradedAssessment = mocks.confirmPracticeReading.mock.calls[0][3]
    expect(flaggedCount(sent)).toBe(0)
    expect(sent.sections[1].items[0].student_response).toBe('vīta')
    expect(mocks.planPractice).toHaveBeenCalledWith('t', 'Alex', 7)
  })

  it('lets the parent correct a misreading before it is saved', async () => {
    await readQuiz()
    fireEvent.change(screen.getByLabelText('Answer written for Part 1 #6'), { target: { value: 'volat' } })
    fireEvent.click(screen.getByRole('button', { name: 'Looks right' }))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm and plan practice' }))
    await waitFor(() => expect(mocks.confirmPracticeReading).toHaveBeenCalled())
    expect(mocks.confirmPracticeReading.mock.calls[0][3].sections[0].items[1].student_response).toBe('volat')
  })

  it('lets the parent leave out a question that was read wrongly, and put it back', async () => {
    await readQuiz()
    const confirm = screen.getByRole('button', { name: 'Confirm and plan practice' }) as HTMLButtonElement
    expect(confirm.disabled).toBe(true)
    // The flagged question's wording itself was misread: leave it out.
    fireEvent.click(screen.getByRole('button', { name: 'Leave out Part 2 #4' }))
    expect(screen.queryByText('The macron on the i is unclear')).toBeNull()
    expect(screen.getByText(/Bede will not check or practice this question/)).toBeTruthy()
    // Leaving it out settles it, and it no longer counts in the teacher's tally.
    expect(confirm.disabled).toBe(false)
    expect(screen.getByText('2 of 3, by the teacher\'s marks')).toBeTruthy()
    // Putting it back brings the flag back.
    fireEvent.click(screen.getByRole('button', { name: 'Put back Part 2 #4' }))
    expect(confirm.disabled).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Leave out Part 2 #4' }))
    fireEvent.click(confirm)
    await waitFor(() => expect(mocks.confirmPracticeReading).toHaveBeenCalled())
    const sent: GradedAssessment = mocks.confirmPracticeReading.mock.calls[0][3]
    expect(sent.sections[1].items[0].excluded).toBe(true)
    // The server is told, not trusted to infer: the flag itself is unchanged.
    expect(sent.sections[1].items[0].ask_parent).toBe('The macron on the i is unclear')
  })
})

describe('approving', () => {
  async function toPlan() {
    await readQuiz()
    fireEvent.click(screen.getByRole('button', { name: 'Looks right' }))
    fireEvent.click(screen.getByRole('button', { name: 'Confirm and plan practice' }))
    await screen.findByText(/Practice set/)
  }

  it('approves only the items the parent kept', async () => {
    await toPlan()
    fireEvent.click(screen.getByLabelText('Include item 2'))
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    await screen.findByText(/Approved\./)
    const [, , setId, sent] = mocks.approvePracticeSet.mock.calls[0]
    expect(setId).toBe(11)
    expect(sent.items.map((i: { prompt: string }) => i.prompt)).toEqual(['A duck flying. Quid est? Quid agit?'])
  })

  it('prints only the items the parent kept, with name and date lines and no answers', async () => {
    await toPlan()
    printed.sheets.length = 0
    printed.html.length = 0
    fireEvent.click(screen.getByLabelText('Include item 2'))
    fireEvent.click(screen.getByRole('button', { name: 'Print worksheet' }))
    await waitFor(() => expect(printed.html).toHaveLength(1))
    expect(printed.sheets[0]).toMatchObject({ copies: ['student'], title: 'Practice' })
    expect(printed.html[0]).toContain('A duck flying. Quid est? Quid agit?')
    expect(printed.html[0]).not.toContain('A bird drinking')
    expect(printed.html[0]).toContain('Name <span class="fill">')
    expect(printed.html[0]).toContain('Date <span class="fill">')
    expect(printed.html[0]).not.toContain('Anas est. Anas volat.')
  })

  it('discards without saving anything for the child', async () => {
    await toPlan()
    fireEvent.click(screen.getByRole('button', { name: 'Discard' }))
    await screen.findByText(/Discarded\./)
    expect(mocks.approvePracticeSet).not.toHaveBeenCalled()
  })

  it('separates what to work on from what is for the parent only', async () => {
    await toPlan()
    expect(screen.getByText('What to work on')).toBeTruthy()
    expect(screen.getByText('Part 1 #5: wrote avis (bird) for anas (duck)')).toBeTruthy()
    expect(screen.getByText('Just for you (not shown to your child)')).toBeTruthy()
    expect(screen.getByText('Part 1: single words where sentences were asked')).toBeTruthy()
    expect(screen.getByText('Matched every colour word to its colour')).toBeTruthy()
  })
})

it('starts over when the parent switches to another child', async () => {
  const { rerender } = render(<PracticeCoach token="t" studentName="Alex" />)
  fireEvent.click(screen.getByRole('button', { name: 'Start' }))
  await screen.findByRole('option', { name: 'Latin' })
  fireEvent.change(screen.getByLabelText(/PDF of the graded pages/), { target: { files: [png()] } })
  fireEvent.click(screen.getByRole('button', { name: 'Read the quiz' }))
  await screen.findByText('3 of 4, by the teacher\'s marks')
  rerender(<PracticeCoach token="t" studentName="Bea" />)
  expect(screen.queryByText('3 of 4, by the teacher\'s marks')).toBeNull()
})

it('is written in Spanish for a Spanish session', async () => {
  i18n.changeLanguage('es')
  render(<PracticeCoach token="t" studentName="Alex" />)
  expect(screen.getByText('Práctica a partir de una prueba calificada')).toBeTruthy()
})

describe('PDF and iPhone uploads', () => {
  it('offers JPEG, PNG, WebP, AVIF and PDF, and leaves HEIC out so iPhones send a JPEG', async () => {
    await openAndPick()
    const input = screen.getByLabelText(/PDF of the graded pages/) as HTMLInputElement
    const accepted = input.accept.split(',')
    for (const kind of ['image/jpeg', 'image/png', 'image/webp', 'image/avif', 'application/pdf', '.pdf']) {
      expect(accepted).toContain(kind)
    }
    expect(input.accept).not.toMatch(/heic/i)
    expect(input.accept).toBe(PRACTICE_ACCEPT)
    expect(input.multiple).toBe(true)
  })

  it('sends a picked PDF to the reader as bare base64, like any other page', async () => {
    render(<PracticeCoach token="t" studentName="Alex" />)
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    await screen.findByRole('option', { name: 'Latin' })
    const pdf = new File([new TextEncoder().encode('%PDF-1.7 scan')], 'quiz.pdf', { type: 'application/pdf' })
    fireEvent.change(screen.getByLabelText(/PDF of the graded pages/), { target: { files: [pdf] } })
    fireEvent.click(screen.getByRole('button', { name: 'Read the quiz' }))
    await waitFor(() => expect(mocks.readPracticePhotos).toHaveBeenCalled())
    const data = mocks.readPracticePhotos.mock.calls[0][2].pages[0].data as string
    expect(atob(data)).toBe('%PDF-1.7 scan')
    expect(data).not.toMatch(/^data:/)
  })

  it('keeps the upload note short, and does not overclaim about the photos (en)', async () => {
    await openAndPick()
    expect(screen.getByText('Photos or PDFs, up to 25 MB each.')).toBeTruthy()
    // Owner direction: the coach does not list what it cannot read, or how files are checked.
    expect(screen.queryByText(/HEIC/)).toBeNull()
    expect(screen.queryByText(/scripts, attachments, forms/)).toBeNull()
    expect(screen.getByText(/not saved to the database or a file by Bede; they are held in memory while the request runs/)).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/never the photos|virus-free|malware-free/i)
  })

  it('says the same in Spanish', async () => {
    i18n.changeLanguage('es')
    render(<PracticeCoach token="t" studentName="Alex" />)
    fireEvent.click(screen.getByRole('button', { name: /Comenzar|Empezar|Iniciar/ }))
    await screen.findByRole('option', { name: 'Latin' })
    expect(screen.getByText('Fotos o PDF, hasta 25 MB cada uno.')).toBeTruthy()
    expect(screen.getByText(/no guarda las fotos en la base de datos ni en un archivo/)).toBeTruthy()
  })
})

/** A file input as a browser treats it: picking the SAME selection again
 * fires no change event, until the page clears the input's value. jsdom
 * fires whatever it is told, so this models the browser's rule and observes
 * whether the component cleared the value. */
function browserFileInput(input: HTMLInputElement) {
  let selected = ''
  Object.defineProperty(input, 'value', {
    configurable: true,
    get: () => selected,
    set: (v: string) => { if (v === '') selected = '' },
  })
  return (files: File[]) => {
    const key = files.map((f) => f.name).join('|')
    if (key === selected) return false
    selected = key
    fireEvent.change(input, { target: { files } })
    return true
  }
}

describe('retrying after a failed read', () => {
  it('lets the parent pick the same file again and read it', async () => {
    mocks.readPracticePhotos.mockRejectedValueOnce(new Error('The pages could not be read.'))
    render(<PracticeCoach token="t" studentName="Alex" />)
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    await screen.findByRole('option', { name: 'Latin' })
    const input = screen.getByLabelText(/PDF of the graded pages/) as HTMLInputElement
    const pick = browserFileInput(input)
    const button = () => screen.getByRole('button', { name: 'Read the quiz' }) as HTMLButtonElement

    expect(pick([png()])).toBe(true)
    fireEvent.click(button())
    await screen.findByText('The pages could not be read.')
    expect(button().disabled).toBe(true)  // the list was cleared

    // The same file, picked again, must reach the component.
    expect(screen.getByLabelText(/PDF of the graded pages/)).toBe(input)
    expect(pick([png()])).toBe(true)
    expect(button().disabled).toBe(false)
    fireEvent.click(button())
    await screen.findByText('3 of 4, by the teacher\'s marks')
  })

  it('clears the picker when an oversized file is refused, so a retry is seen', async () => {
    render(<PracticeCoach token="t" studentName="Alex" />)
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    await screen.findByRole('option', { name: 'Latin' })
    const input = screen.getByLabelText(/PDF of the graded pages/) as HTMLInputElement
    const pick = browserFileInput(input)
    const huge = new File([new Uint8Array(26 * 1024 * 1024)], 'big.png', { type: 'image/png' })
    expect(pick([huge])).toBe(true)
    expect(input.value).toBe('')
  })
})

describe('adding pages one pick at a time', () => {
  const pg = (name: string, bytes = 4) => new File([new Uint8Array(bytes)], name, { type: 'image/png' })
  const sized = (name: string, size: number) => Object.defineProperty(pg(name), 'size', { value: size })
  async function open() {
    render(<PracticeCoach token="t" studentName="Alex" />)
    fireEvent.click(screen.getByRole('button', { name: 'Start' }))
    await screen.findByRole('option', { name: 'Latin' })
    return screen.getByLabelText(/PDF of the graded pages/) as HTMLInputElement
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

describe('leaving the page', () => {
  // True when the browser would ask before a refresh or a closed tab.
  const asks = () => !window.dispatchEvent(new Event('beforeunload', { cancelable: true }))

  it('asks first from the reading until the parent approves, then stops', async () => {
    await openAndPick()
    expect(asks()).toBe(false)
    fireEvent.click(screen.getByRole('button', { name: 'Read the quiz' }))
    await screen.findByText('3 of 4, by the teacher\'s marks')
    expect(asks()).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: /Looks right/ }))
    fireEvent.click(screen.getByRole('button', { name: /Confirm and plan practice/ }))
    const approve = await screen.findByRole('button', { name: /Approve/ })
    expect(asks()).toBe(true)
    fireEvent.click(approve)
    await waitFor(() => expect(mocks.approvePracticeSet).toHaveBeenCalled())
    await waitFor(() => expect(asks()).toBe(false))
  })
})
