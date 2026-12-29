/**
 * Orator's Studio: choose a passage, take a part in a scene while Bede reads
 * the others, rehearse with the child's own choice of aids, say it aloud or
 * type it, and check the words, with no count, score or pace anywhere.
 */
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import { applyAid, elapsedLabel, isMine, speechLanguage } from '../utils/oratorAids'
import { appendHeard, MAX_ATTEMPT_CHARS } from '../services/oratorsStudioApi'
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'

const voice = vi.hoisted(() => ({
  onFinal: null as null | ((t: string) => void),
  language: '',
  isListening: false,
  isSupported: true,
  start: vi.fn(),
  release: vi.fn(),
  stop: vi.fn(),
}))
vi.mock('../hooks/useHybridVoiceInput', () => ({
  useHybridVoiceInput: (opts: { onFinal: (t: string) => void; language: string }) => {
    voice.onFinal = opts.onFinal
    voice.language = opts.language
    return {
      isListening: voice.isListening, isTranscribing: false, interim: '', micError: null, clearMicError: () => {},
      isSupported: voice.isSupported, start: voice.start, startHold: voice.start, release: voice.release,
      stop: voice.stop, prewarm: () => {}, cancelPrewarm: () => {},
    }
  },
}))

import OratorsStudio from './OratorsStudio'
import { householdOratorTransport } from '../services/oratorsStudioApi'

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })

const SUMMARY = (id: string, title: string, kind: string, extra = {}) => ({
  id, title, kind, source: `${title} source`, lang: 'en', parts: [], checks: true, aids: true, lines: 2, ...extra,
})
const LIBRARY = {
  suggested: 'shakespeare.where_the_bee',
  passages: [
    SUMMARY('scene.witches', 'When shall we three meet again', 'scene',
      { parts: ['First Witch', 'Second Witch', 'Third Witch'] }),
    SUMMARY('shakespeare.where_the_bee', 'Where the bee sucks', 'shakespeare'),
    SUMMARY('prayer.glory_be', 'Glory Be (Doxology)', 'prayer', { checks: false, aids: false }),
    SUMMARY('scripture.great_commandment', 'The Great Commandment', 'scripture', { checks: false }),
  ],
}
const BEE = { ...LIBRARY.passages[1], note: '', turns: [{ speaker: null, lines: ['Where the bee sucks, there suck I:', "In a cowslip's bell I lie;"] }] }
const WITCHES = {
  ...LIBRARY.passages[0], note: '',
  turns: [
    { speaker: 'First Witch', lines: ['When shall we three meet again', 'In thunder, lightning, or in rain?'] },
    { speaker: 'Second Witch', lines: ["When the hurlyburly's done,"] },
    { speaker: 'All', lines: ['Fair is foul, and foul is fair:'] },
  ],
}
const PRAYER = { ...LIBRARY.passages[2], note: '', turns: [{ speaker: null, lines: ['Glory be to the Father.', 'As it was in the beginning.'] }] }
const SCRIPTURE = { ...LIBRARY.passages[3], note: '', turns: [{ speaker: null, lines: ['Thou shalt love the Lord thy God.'] }] }
const COMPARISON = {
  heard_nothing: false,
  lines: [
    [{ word: 'Where', status: 'said' }, { word: 'the', status: 'said' }, { word: 'bee', status: 'swapped', heard: 'see' },
      { word: 'sucks,', status: 'missed' }],
    [{ word: 'In', status: 'said' }, { word: 'and', status: 'added' }],
  ],
}

const route = async (url: string, _init?: RequestInit) => {
  const u = String(url)
  if (u.endsWith('/passages')) return json(LIBRARY)
  if (u.endsWith('/passages/shakespeare.where_the_bee')) return json(BEE)
  if (u.endsWith('/passages/scene.witches')) return json(WITCHES)
  if (u.endsWith('/passages/prayer.glory_be')) return json(PRAYER)
  if (u.endsWith('/passages/scripture.great_commandment')) return json(SCRIPTURE)
  if (u.endsWith('/compare')) return json(COMPARISON)
  if (u.endsWith('/rehearsals')) return json({ recorded: true })
  if (u.endsWith('/own-passage/file')) return json({ text: 'Fair is foul, and foul is fair' })
  if (u.endsWith('/own-passage')) {
    const text = JSON.parse(String(_init?.body)).text as string
    return json({ passage: { id: 'own.abc', title: 'Fair is foul', kind: 'own', source: 'Your own passage', lang: 'en',
      parts: [], checks: true, aids: true, lines: 1, note: '', turns: [{ speaker: null, lines: [text] }] } })
  }
  return json({}, 404)
}
const fetchMock = vi.fn(route)

beforeEach(() => {
  i18n.changeLanguage('en')
  fetchMock.mockClear()
  fetchMock.mockImplementation(route)
  voice.start.mockClear(); voice.release.mockClear(); voice.stop.mockClear()
  voice.isListening = false
  voice.isSupported = true
  vi.stubGlobal('fetch', fetchMock)
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.useRealTimers() })

const posts = (path: string) => fetchMock.mock.calls
  .filter(([u, i]) => String(u).endsWith(path) && (i as RequestInit | undefined)?.method === 'POST')
  .map(([, i]) => JSON.parse(String((i as RequestInit).body)))

/** Types an attempt the way a child does: "Type it instead" first, when the
 * microphone is offered. */
function typeAttempt(value: string) {
  const toggle = screen.queryByRole('button', { name: en.oratorsStudio.typeInstead })
  if (toggle) fireEvent.click(toggle)
  fireEvent.change(screen.getByLabelText(en.oratorsStudio.attemptLabel), { target: { value } })
}

async function open(title: string, onSpeak?: (t: string) => void) {
  render(<OratorsStudio token="t" transport={householdOratorTransport('t', 'Ada')} onClose={() => {}} onSpeak={onSpeak} />)
  fireEvent.click(await screen.findByRole('button', { name: new RegExp(title) }))
}

describe('the aids', () => {
  it('shows first letters, blanks or nothing, keeping punctuation', () => {
    const line = 'In thunder, lightning, or in rain?'
    expect(applyAid(line, 'full')).toBe(line)
    expect(applyAid(line, 'first_letters')).toBe('I t, l, o i r?')
    expect(applyAid(line, 'blanks')).toBe('__ _______, _________, __ __ ____?')
    expect(applyAid(line, 'hidden')).toBe('')
    expect(applyAid('Dios te salve, María', 'first_letters')).toBe('D t s, M')
  })

  it('counts time up only, and knows whose turn it is', () => {
    expect(elapsedLabel(0)).toBe('0:00')
    expect(elapsedLabel(75)).toBe('1:15')
    expect(isMine(null, null) && isMine('All', 'Bottom') && isMine('Bottom', 'Bottom')).toBe(true)
    expect(isMine('Quince', 'Bottom')).toBe(false)
    expect(speechLanguage('es')).toBe('es-MX')
    expect(speechLanguage('la')).toBe('la')
  })
})

describe('OratorsStudio', () => {
  it('lists the passages with the parent\'s Art & Music pick first', async () => {
    render(<OratorsStudio token="t" transport={householdOratorTransport('t', 'Ada')} onClose={() => {}} />)
    const list = await screen.findByTestId('orator-passages')
    const titles = within(list).getAllByRole('button').map((b) => b.textContent ?? '')
    expect(titles[0]).toContain('Where the bee sucks')
    expect(titles[0]).toContain(en.oratorsStudio.suggested)
    expect(titles[1]).toContain(en.oratorsStudio.kind.scene)
  })

  it('guides the choice: how it works in three steps, and the passages under plain headings', async () => {
    render(<OratorsStudio token="t" transport={householdOratorTransport('t', 'Ada')} onClose={() => {}} />)
    const how = await screen.findByTestId('orator-how')
    expect(within(how).getAllByRole('listitem').map((li) => li.textContent))
      .toEqual([en.oratorsStudio.how1, en.oratorsStudio.how2, en.oratorsStudio.how3])
    const headings = within(screen.getByTestId('orator-passages')).getAllByRole('heading').map((h) => h.textContent)
    // The suggested passage first, then one heading per kind present, in order.
    expect(headings).toEqual([
      en.oratorsStudio.group.suggested, en.oratorsStudio.group.scene,
      en.oratorsStudio.group.prayer, en.oratorsStudio.group.scripture,
    ])
    for (const lang of [en, es]) {
      for (const key of ['suggested', 'shakespeare', 'scene', 'poem', 'parent', 'prayer', 'scripture']) {
        expect(lang.oratorsStudio.group[key as keyof typeof lang.oratorsStudio.group]).toBeTruthy()
      }
    }
  })

  it('opens each step at its top', async () => {
    const scrolledTo = vi.fn()
    Element.prototype.scrollTo = scrolledTo as unknown as typeof Element.prototype.scrollTo
    await open('Where the bee sucks')
    await screen.findByText(en.oratorsStudio.aidTip)
    expect(scrolledTo).toHaveBeenCalledWith({ top: 0 })
  })

  it('says how to use the aids, and brings the check into view', async () => {
    const scrolled = vi.fn()
    Element.prototype.scrollIntoView = scrolled
    await open('Where the bee sucks')
    expect(await screen.findByText(en.oratorsStudio.aidTip)).toBeTruthy()
    typeAttempt('Where the see')
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.compare }))
    expect(await screen.findByTestId('orator-comparison')).toBeTruthy()
    await waitFor(() => expect(scrolled).toHaveBeenCalled())
  })

  it('rehearses a passage with the child\'s choice of aids and a line shown on request', async () => {
    await open('Where the bee sucks')
    expect(await screen.findByText('Where the bee sucks, there suck I:')).toBeTruthy()
    fireEvent.click(screen.getByRole('radio', { name: en.oratorsStudio.aid.first_letters }))
    expect(screen.getByText('W t b s, t s I:')).toBeTruthy()
    fireEvent.click(screen.getByRole('radio', { name: en.oratorsStudio.aid.hidden }))
    expect(within(screen.getByTestId('orator-script')).queryByText(/bee sucks/)).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.showLine }))
    expect(screen.getByText('Where the bee sucks, there suck I:')).toBeTruthy()
    expect(screen.queryByText("In a cowslip's bell I lie;")).toBeNull()
  })

  it('checks typed words and marks them plainly, with no count, score or pace', async () => {
    await open('Where the bee sucks')
    await screen.findByText('Where the bee sucks, there suck I:')
    typeAttempt('where the see in and')
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.compare }))
    const view = await screen.findByTestId('orator-comparison')
    expect(posts('/compare')).toEqual([{ passage_id: 'shakespeare.where_the_bee', turn: 0, text: 'where the see in and' }])
    expect(view.querySelector('[data-status="swapped"]')?.textContent).toContain('Bede heard: see')
    expect(view.querySelector('[data-status="missed"]')?.textContent).toContain('sucks,')
    expect(view.querySelector('[data-status="added"]')?.textContent).toContain('and')
    expect(view.textContent).toContain(en.oratorsStudio.heardNote)
    const all = document.body.textContent ?? ''
    expect(all).not.toMatch(/%|score|out of|\d+ of \d+|too slow|faster|seconds left|remaining/i)
  })

  it('fills the words from the voice and stops recording on "I\'m done"', async () => {
    await open('Where the bee sucks')
    await screen.findByText('Where the bee sucks, there suck I:')
    expect(voice.language).toBe('en-US')
    fireEvent.click(screen.getByTestId('orator-mic'))
    expect(voice.start).toHaveBeenCalledTimes(1)
    act(() => voice.onFinal!('where the bee sucks'))
    expect((screen.getByLabelText(en.oratorsStudio.attemptLabel) as HTMLTextAreaElement).value).toBe('where the bee sucks')
    // Spoken words are checked straight away: no extra press.
    await screen.findByTestId('orator-comparison')
    expect(posts('/compare')).toEqual([{ passage_id: 'shakespeare.where_the_bee', turn: 0, text: 'where the bee sucks' }])
    act(() => voice.onFinal!('there suck I'))
    expect((screen.getByLabelText(en.oratorsStudio.attemptLabel) as HTMLTextAreaElement).value).toBe('where the bee sucks there suck I')
  })

  it('keeps the screen simple: the words box waits behind "Type it instead" while the microphone works', async () => {
    await open('Where the bee sucks')
    await screen.findByText('Where the bee sucks, there suck I:')
    expect(screen.queryByLabelText(en.oratorsStudio.attemptLabel)).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.typeInstead }))
    expect(screen.getByLabelText(en.oratorsStudio.attemptLabel)).toBeTruthy()
  })

  it('practices the student\'s own typed passage and sends it with each check', async () => {
    render(<OratorsStudio token="t" transport={householdOratorTransport('t', 'Ada')} onClose={() => {}} />)
    fireEvent.click(await screen.findByRole('button', { name: en.oratorsStudio.ownOpen }))
    const use = screen.getByRole('button', { name: en.oratorsStudio.ownUse })
    expect((use as HTMLButtonElement).disabled).toBe(true)
    fireEvent.change(screen.getByLabelText(en.oratorsStudio.ownLabel), { target: { value: 'The rain it raineth every day' } })
    fireEvent.click(use)
    expect(await screen.findByText('The rain it raineth every day')).toBeTruthy()
    expect(posts('/own-passage')).toEqual([{ text: 'The rain it raineth every day', prayer_or_scripture: false }])
    typeAttempt('the rain it raineth')
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.compare }))
    await screen.findByTestId('orator-comparison')
    expect(posts('/compare')[0]).toEqual({
      passage_id: 'own.abc', turn: 0, text: 'the rain it raineth', own_text: 'The rain it raineth every day' })
  })

  it('reads a file the student adds into the box to check, and refuses other kinds before sending', async () => {
    render(<OratorsStudio token="t" transport={householdOratorTransport('t', 'Ada')} onClose={() => {}} />)
    fireEvent.click(await screen.findByRole('button', { name: en.oratorsStudio.ownOpen }))
    const input = screen.getByTestId('orator-own-file')
    fireEvent.change(input, { target: { files: [new File(['MZ'], 'game.exe', { type: 'application/x-msdownload' })] } })
    expect(await screen.findByText(en.oratorsStudio.ownFileKind)).toBeTruthy()
    expect(posts('/own-passage/file')).toEqual([])
    fireEvent.change(input, { target: { files: [new File(['fake png'], 'page.png', { type: 'image/png' })] } })
    await waitFor(() => expect((screen.getByLabelText(en.oratorsStudio.ownLabel) as HTMLTextAreaElement).value)
      .toBe('Fair is foul, and foul is fair'))
    expect(posts('/own-passage/file')).toEqual([{ kind: 'image', content_base64: btoa('fake png') }])
    expect(screen.getByText(en.oratorsStudio.ownReadDone)).toBeTruthy()
  })

  it('says when only the first part of a long file is in the box', async () => {
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => String(url).endsWith('/own-passage/file')
      ? json({ text: 'Fair is foul', cut: true }) : route(url, init))
    render(<OratorsStudio token="t" transport={householdOratorTransport('t', 'Ada')} onClose={() => {}} />)
    fireEvent.click(await screen.findByRole('button', { name: en.oratorsStudio.ownOpen }))
    fireEvent.change(screen.getByTestId('orator-own-file'), { target: { files: [new File(['long'], 'play.txt', { type: 'text/plain' })] } })
    expect(await screen.findByText(en.oratorsStudio.ownReadCut)).toBeTruthy()
    expect(screen.queryByText(en.oratorsStudio.ownReadDone)).toBeNull()
  })

  it('sends "prayer or Scripture" with the student\'s own passage when ticked', async () => {
    render(<OratorsStudio token="t" transport={householdOratorTransport('t', 'Ada')} onClose={() => {}} />)
    fireEvent.click(await screen.findByRole('button', { name: en.oratorsStudio.ownOpen }))
    fireEvent.change(screen.getByLabelText(en.oratorsStudio.ownLabel), { target: { value: 'Glory be to the Father' } })
    fireEvent.click(screen.getByRole('checkbox', { name: en.oratorsStudio.ownFaith }))
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.ownUse }))
    await waitFor(() => expect(posts('/own-passage')).toEqual([{ text: 'Glory be to the Father', prayer_or_scripture: true }]))
  })

  it('shows the safeguarding reply instead of a passage', async () => {
    fetchMock.mockImplementation(async (url: string, init?: RequestInit) => {
      if (String(url).endsWith('/own-passage')) return json({ safeguarding: true, message: 'Please talk to a grown-up.' })
      return route(url, init)
    })
    render(<OratorsStudio token="t" transport={householdOratorTransport('t', 'Ada')} onClose={() => {}} />)
    fireEvent.click(await screen.findByRole('button', { name: en.oratorsStudio.ownOpen }))
    fireEvent.change(screen.getByLabelText(en.oratorsStudio.ownLabel), { target: { value: 'something' } })
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.ownUse }))
    expect(await screen.findByText('Please talk to a grown-up.')).toBeTruthy()
    expect(screen.queryByTestId('orator-script')).toBeNull()
  })

  it('always offers typing, even with no microphone', async () => {
    voice.isSupported = false
    await open('Where the bee sucks')
    await screen.findByText('Where the bee sucks, there suck I:')
    expect(screen.queryByTestId('orator-mic')).toBeNull()
    expect(screen.getByLabelText(en.oratorsStudio.attemptLabel)).toBeTruthy()
  })

  it('takes a part in a scene while Bede reads the other parts in Bede\'s voice', async () => {
    const onSpeak = vi.fn()
    await open('When shall we three', onSpeak)
    fireEvent.click(await screen.findByRole('button', { name: 'Second Witch' }))
    // The First Witch speaks first: Bede reads it, and the child goes on.
    await waitFor(() => expect(onSpeak).toHaveBeenCalledWith('When shall we three meet again In thunder, lightning, or in rain?'))
    expect(screen.getByTestId('orator-their-turn').textContent).toContain(en.oratorsStudio.bedeReads)
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.hearAgain }))
    expect(onSpeak).toHaveBeenCalledTimes(2)
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.next }))
    // The Second Witch is the child.
    expect(await screen.findByTestId('orator-my-turn')).toBeTruthy()
    expect(onSpeak).toHaveBeenCalledTimes(2)
    typeAttempt('when the hurly burly')
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.compare }))
    await screen.findByTestId('orator-comparison')
    expect(posts('/compare')[0].turn).toBe(1)
    // What the child said is never spoken.
    for (const [text] of onSpeak.mock.calls) expect(text).not.toMatch(/hurly burly/)
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.next }))
    // "All" is said by every part, the child included.
    expect(await screen.findByTestId('orator-my-turn')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.finish }))
    expect(await screen.findByText(en.oratorsStudio.finishedTitle.replace('{{title}}', 'When shall we three meet again'))).toBeTruthy()
    const [done] = posts('/rehearsals')
    expect(done.passage_id).toBe('scene.witches')
    expect(done.rehearsal_id.length).toBeGreaterThanOrEqual(8)
  })

  it('with no working voice the other parts are on screen and the rehearsal goes on', async () => {
    await open('When shall we three')
    fireEvent.click(await screen.findByRole('button', { name: 'Third Witch' }))
    expect((await screen.findByTestId('orator-their-turn')).textContent).toContain(en.oratorsStudio.readOnScreen)
    expect(within(screen.getByTestId('orator-script')).getByText('When shall we three meet again')).toBeTruthy()
    expect(screen.queryByRole('button', { name: en.oratorsStudio.hearAgain })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.next }))
    expect(await screen.findByText("When the hurlyburly's done,")).toBeTruthy()
  })

  it('shows a prayer in full, with Bede reading along: no check, no aids, no clock', async () => {
    const onSpeak = vi.fn()
    await open('Glory Be', onSpeak)
    expect(await screen.findByTestId('orator-not-checked')).toBeTruthy()
    expect(screen.queryByRole('button', { name: en.oratorsStudio.compare })).toBeNull()
    expect(screen.queryByRole('radiogroup')).toBeNull()
    expect(screen.queryByRole('button', { name: en.oratorsStudio.showLine })).toBeNull()
    expect(screen.queryByTestId('orator-timer')).toBeNull()
    // Nothing to check, so no words box and no microphone either.
    expect(screen.queryByLabelText(en.oratorsStudio.attemptLabel)).toBeNull()
    expect(screen.queryByTestId('orator-mic')).toBeNull()
    expect(screen.getByText('Glory be to the Father.')).toBeTruthy()
    expect(screen.getByText('As it was in the beginning.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.hear }))
    expect(onSpeak).toHaveBeenCalledWith('Glory be to the Father. As it was in the beginning.')
    expect(posts('/compare')).toEqual([])
  })

  it('Scripture keeps the memory aids but has no check and no clock', async () => {
    await open('The Great Commandment')
    expect(await screen.findByTestId('orator-not-checked')).toBeTruthy()
    expect(screen.getByRole('radio', { name: en.oratorsStudio.aid.first_letters })).toBeTruthy()
    expect(screen.queryByRole('button', { name: en.oratorsStudio.compare })).toBeNull()
    expect(screen.queryByTestId('orator-timer')).toBeNull()
  })

  it('keeps the words within what the server checks, however long the speaking', async () => {
    expect(appendHeard('', '  hello  ')).toBe('hello')
    expect(appendHeard('one', 'two')).toBe('one two')
    expect(appendHeard('a'.repeat(3998), 'bcdef')).toHaveLength(MAX_ATTEMPT_CHARS)
    await open('Where the bee sucks')
    await screen.findByText('Where the bee sucks, there suck I:')
    act(() => voice.onFinal!('word '.repeat(900)))
    act(() => voice.onFinal!('and still more words'))
    const box = screen.getByLabelText(en.oratorsStudio.attemptLabel) as HTMLTextAreaElement
    expect(box.value.length).toBe(MAX_ATTEMPT_CHARS)
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.compare }))
    await screen.findByTestId('orator-comparison')
    expect(posts('/compare')[0].text.length).toBeLessThanOrEqual(MAX_ATTEMPT_CHARS)
  })

  it('says when only the opening of a long passage was checked', async () => {
    fetchMock.mockImplementation(async (url: string) => {
      const u = String(url)
      if (u.endsWith('/compare')) return json({ ...COMPARISON, checked_all: false })
      if (u.endsWith('/passages')) return json(LIBRARY)
      if (u.endsWith('/passages/shakespeare.where_the_bee')) return json(BEE)
      return json({}, 404)
    })
    await open('Where the bee sucks')
    await screen.findByText('Where the bee sucks, there suck I:')
    typeAttempt('where')
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.compare }))
    expect((await screen.findByTestId('orator-partial')).textContent).toBe(en.oratorsStudio.checkedOpening)
  })

  it('"Start again from the top" reads the other part\'s opening line again', async () => {
    const onSpeak = vi.fn()
    await open('When shall we three', onSpeak)
    fireEvent.click(await screen.findByRole('button', { name: 'Second Witch' }))
    await waitFor(() => expect(onSpeak).toHaveBeenCalledTimes(1))
    fireEvent.click(screen.getByRole('button', { name: en.oratorsStudio.startOver }))
    await waitFor(() => expect(onSpeak).toHaveBeenCalledTimes(2))
    expect(onSpeak.mock.calls[1][0]).toBe('When shall we three meet again In thunder, lightning, or in rain?')
  })

  it('nothing on the screen reacts to the time: it is only shown', () => {
    const src = readFileSync(resolve(__dirname, 'OratorsStudio.tsx'), 'utf8')
    const uses = [...src.matchAll(/\bseconds\b/g)].map((m) => src.slice(Math.max(0, m.index! - 30), m.index! + 10))
    // Declared, reset at a (re)start, and shown through elapsedLabel: nothing else.
    expect(uses.length).toBe(2)
    expect(src).toMatch(/const \[seconds, setSeconds\] = useState\(0\)/)
    expect(src).toMatch(/\{elapsedLabel\(seconds\)\}/)
    expect(src).not.toMatch(/seconds\s*[<>]=?|[<>]=?\s*seconds/)
  })

  it('counts the time up from zero and never shows a target', async () => {
    // The passage list loads on real time; the clock is then frozen, with no
    // drift, before the rehearsal starts, so every second below is one the
    // test chose. (The first version let real time advance the fake clock and
    // advanced it before the timer's effect had run: alone, or on a slow
    // runner, nothing was ticking yet and it read 0:00.)
    render(<OratorsStudio token="t" transport={householdOratorTransport('t', 'Ada')} onClose={() => {}} />)
    const choice = await screen.findByRole('button', { name: /Where the bee sucks/ })
    vi.useFakeTimers()
    fireEvent.click(choice)
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })   // the passage arrives, the timer starts
    screen.getByText('Where the bee sucks, there suck I:')
    const timer = screen.getByTestId('orator-timer')
    expect(timer.textContent).toBe('Time0:00')
    await act(async () => { await vi.advanceTimersByTimeAsync(999) })
    expect(timer.textContent).toBe('Time0:00')
    await act(async () => { await vi.advanceTimersByTimeAsync(1) })
    expect(timer.textContent).toBe('Time0:01')
    await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
    expect(timer.textContent).toBe('Time0:03')
    fireEvent.click(within(timer).getByRole('button', { name: en.oratorsStudio.pause }))
    await act(async () => { await vi.advanceTimersByTimeAsync(5000) })
    expect(timer.textContent).toBe('Time0:03')
    expect(timer.textContent).not.toMatch(/\//)
  })

  it('every screen word has a Spanish twin, and none speaks of pace or a score', () => {
    const keys = (o: object, p = ''): string[] => Object.entries(o).flatMap(([k, v]) =>
      typeof v === 'object' ? keys(v as object, `${p}${k}.`) : [`${p}${k}`])
    expect(keys(es.oratorsStudio).sort()).toEqual(keys(en.oratorsStudio).sort())
    const words = JSON.stringify([en.oratorsStudio, es.oratorsStudio]).toLowerCase()
    for (const banned of ['score', 'percent', '%', 'too slow', 'faster', 'grade:', 'stars', 'accuracy', 'puntuación', 'rápido']) {
      expect(words).not.toContain(banned)
    }
  })
})
