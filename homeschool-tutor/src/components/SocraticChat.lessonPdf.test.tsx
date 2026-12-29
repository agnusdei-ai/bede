/**
 * The photo button also takes a PDF, whose text goes into the input box.
 * Everything that path says to a child (the errors, the "PDF ready" banner,
 * the button labels) is translated, so a Spanish child sees no English.
 */
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'
import SocraticChat from './SocraticChat'

const CONFIG = {
  student_name: 'Ada',
  grade: '4',
  grade_stage: '3-5',
  subjects: ['living_books'],
} as unknown as SessionConfig

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

let extractOk = true
let cut = false
const fetchMock = vi.fn(async (url: string) => {
  if (String(url).endsWith('/tutor/extract-narration')) {
    return extractOk ? json({ text: 'Texto de muestra', cut }) : json({ detail: 'Sample refusal' }, 422)
  }
  // The opener's request never answers; nothing here needs it.
  return new Promise<Response>(() => {})
})

beforeEach(() => {
  extractOk = true
  cut = false
  sessionStorage.clear()
  vi.stubGlobal('fetch', fetchMock)
  fetchMock.mockClear()
  Element.prototype.scrollIntoView = vi.fn()
  act(() => {
    useSessionStore.getState().logout()
    useSessionStore.getState().setAuth('child-token', 'child')
    useSessionStore.getState().setSessionConfig(CONFIG)
    useSessionStore.getState().startSession()
  })
})

afterEach(() => {
  cleanup()
  vi.unstubAllGlobals()
  sessionStorage.clear()
  i18n.changeLanguage('en')
})

function choose(file: File) {
  const input = screen.getByLabelText(es.chat.choosePhotoOrPdf) as HTMLInputElement
  fireEvent.change(input, { target: { files: [file] } })
}

const pdf = (bytes = 10) => new File([new Uint8Array(bytes)], 'leccion.pdf', { type: 'application/pdf' })

describe('a PDF through the photo button, in Spanish', () => {
  beforeEach(() => { i18n.changeLanguage('es') })

  it('labels the button in Spanish and shows the ready banner in Spanish', async () => {
    render(<SocraticChat />)
    expect(screen.getByRole('button', { name: es.chat.attachPhotoOrPdf })).toBeTruthy()
    choose(pdf())
    expect(await screen.findByText('PDF listo: leccion.pdf (texto extraído)')).toBeTruthy()
    expect(screen.getByRole('button', { name: es.chat.removePdf })).toBeTruthy()
    expect(screen.queryByText(/PDF ready|text extracted/)).toBeNull()
  })

  it('says a PDF that is too large is too large, in Spanish', async () => {
    render(<SocraticChat />)
    choose(pdf(5 * 1024 * 1024 + 1))
    expect((await screen.findByRole('alert')).textContent).toBe(es.chat.pdfTooLarge)
  })

  it('says a PDF that could not be read could not be read, in Spanish', async () => {
    extractOk = false
    render(<SocraticChat />)
    choose(pdf())
    expect((await screen.findByRole('alert')).textContent).toBe(es.chat.pdfCouldNotRead)
  })

  it('says a photo of the wrong kind is the wrong kind, in Spanish', async () => {
    render(<SocraticChat />)
    choose(new File(['x'], 'foto.gif', { type: 'image/gif' }))
    expect((await screen.findByRole('alert')).textContent).toBe(es.chat.photoTooLarge)
  })
})

describe('a file longer than one message', () => {
  const addNarration = () => {
    const input = document.querySelector('input[type=file][accept*=".txt"]') as HTMLInputElement
    fireEvent.change(input, { target: { files: [new File(['x'], 'river.txt', { type: 'text/plain' })] } })
  }

  it.each([['en', /only the first part is in the box \(up to 6000 characters\)/],
    ['es', /solo está la primera parte \(hasta 6000 caracteres\)/]])(
    'says the end was left out, in %s', async (lang, words) => {
      cut = true
      i18n.changeLanguage(lang)
      render(<SocraticChat />)
      addNarration()
      expect(await screen.findByText(words)).toBeTruthy()
      expect(screen.getByDisplayValue('Texto de muestra')).toBeTruthy()
    })

  it('says nothing when the whole file fits', async () => {
    render(<SocraticChat />)
    addNarration()
    expect(await screen.findByDisplayValue('Texto de muestra')).toBeTruthy()
    expect(screen.queryByText(/only the first part/)).toBeNull()
  })
})

describe('every new chat string exists in both languages', () => {
  it('has a Spanish string for each English one', () => {
    for (const key of ['photoTooLarge', 'photoCouldNotOpen', 'pdfTooLarge', 'pdfNeedsLesson',
      'pdfCouldNotRead', 'pdfReady', 'removePdf', 'attachPhotoOrPdf', 'choosePhotoOrPdf'] as const) {
      expect(en.chat[key]).toBeTruthy()
      expect(es.chat[key]).toBeTruthy()
      expect(es.chat[key]).not.toBe(en.chat[key])
    }
  })
})
