/**
 * Sound Time's spelling step, kindergarten to grade 2 (homeschool-api/services/
 * k2_practice/phonics.py's build_spelling_*). The screen draws what the
 * server sends and sends only the tile positions tapped. These tests pin the
 * three steps, that the word is spoken and never printed, that only tile
 * positions go to the server, that no score or timer appears and Bede never
 * says "wrong", the target sizes by class contract, that the end of a Sound
 * Time round offers the step only for kindergarten to grade 2 with a voice, that
 * kindergarten's four kinds of question (the letter for a sound, the letter a
 * word starts or ends with, sound boxes) are finishable by taps alone, and that
 * both languages have every key.
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import i18n from '../i18n'
import en from '../i18n/locales/en.json'
import es from '../i18n/locales/es.json'
import type { SpellingLesson, SpellingTask } from '../services/k2SpellingTypes'
import type { PhonicsLesson } from '../services/k2PhonicsTypes'
import { spellingTransport } from '../services/practiceTransports'
import K2SpellingPractice from './K2SpellingPractice'
import K2PhonicsPractice from './K2PhonicsPractice'

const fetchSpellingLesson = vi.hoisted(() => vi.fn())
const answerSpellingTask = vi.hoisted(() => vi.fn())
vi.mock('../services/api', () => ({ fetchSpellingLesson, answerSpellingTask }))

// "cat" from tiles [t, x, a, c, o]: answer positions [3, 2, 0].
const lesson = (): SpellingLesson => ({
  lesson_id: 'S1', area: 'spelling', level: '1', domain: 'k2_spelling', your_turn_tries: 2,
  watch: {
    prompt: { key: 'spell_word', args: { word: 'cat' } },
    display: { kind: 'picture', icon: 'cat', slots: 3 },
    tiles: ['t', 'x', 'a', 'c', 'o'], tile_sounds: ['tuh', 'ks', 'ah', 'kuh', 'aw'],
    answer: { tiles: [3, 2, 0] },
  },
  together: [{
    phase: 'together', index: 0, prompt: { key: 'spell_word', args: { word: 'pig' } },
    display: { kind: 'picture', icon: 'pig', slots: 3 },
    tiles: ['g', 'p', 'e', 'i', 'm'], tile_sounds: ['guh', 'puh', 'eh', 'ih', 'mmm'],
  }],
  your_turn: [{
    phase: 'your_turn', index: 0, prompt: { key: 'spell_word', args: { word: 'sun' } },
    display: { kind: 'picture', icon: 'sun', slots: 3 },
    tiles: ['n', 'u', 's', 'b', 'a'],
  }],
})

const tile = (letter: string) =>
  screen.getAllByRole('button', { name: letter }).find((b) => b.closest('[data-testid="spelling-tiles"]'))!

const open = async (onSpeak = vi.fn(), onClose = vi.fn()) => {
  render(<K2SpellingPractice transport={spellingTransport('tok', 'Sam')} onClose={onClose} onSpeak={onSpeak} />)
  await screen.findByTestId('spelling-line')
  await waitFor(() => expect(onSpeak).toHaveBeenCalled())
  return { onSpeak, onClose }
}

beforeEach(async () => {
  await i18n.changeLanguage('en')
  fetchSpellingLesson.mockReset().mockResolvedValue(lesson())
  answerSpellingTask.mockReset()
})
afterEach(() => { cleanup() })

const SCORE_WORDS = /\b(score|points?|streak|timer|seconds?|wrong|incorrect|fail(ed)?|percent|%)\b/i

describe('K2SpellingPractice', () => {
  it('walks Watch, Together, Your turn, speaking the word and sending only tile positions', async () => {
    const { onSpeak } = await open()
    expect(onSpeak).toHaveBeenCalledWith('Watch me spell cat: c, a, t. That spells cat.')
    // Watch: the spelling is shown in the slots; nothing can be tapped.
    const slots = screen.getByTestId('spelling-slots')
    expect(slots.textContent).toBe('cat')
    expect(tile('x')).toHaveProperty('disabled', true)
    fireEvent.click(screen.getByRole('button', { name: 'Let’s try one' }))

    expect(screen.getByText('Together').getAttribute('aria-current')).toBe('step')
    expect(onSpeak).toHaveBeenLastCalledWith('Spell the word pig.')
    // The word is heard, never printed.
    expect(document.body.textContent).not.toMatch(/\bpig\b/)
    // Together: tapping a tile says its sound and places it.
    fireEvent.click(tile('g'))
    expect(onSpeak).toHaveBeenLastCalledWith('guh')
    // A placed letter can be taken back out.
    fireEvent.click(screen.getByRole('button', { name: 'Take out g' }))
    fireEvent.click(tile('p')); fireEvent.click(tile('i')); fireEvent.click(tile('g'))
    answerSpellingTask.mockResolvedValueOnce({ understood: true, correct: true })
    fireEvent.click(screen.getByRole('button', { name: 'Check' }))
    await screen.findByText('Yes, you spelled it!')
    expect(answerSpellingTask).toHaveBeenCalledWith('tok', 'Sam', 'S1', 'together', 0, [1, 3, 0])
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))

    expect(screen.getByText('Your turn').getAttribute('aria-current')).toBe('step')
    expect(onSpeak).toHaveBeenLastCalledWith('Spell the word sun.')
    // No tile sounds in Your turn.
    onSpeak.mockClear()
    fireEvent.click(tile('n')); fireEvent.click(tile('u')); fireEvent.click(tile('s'))
    expect(onSpeak).not.toHaveBeenCalled()
    answerSpellingTask.mockResolvedValueOnce({ understood: true, correct: false, tries_left: 1 })
    fireEvent.click(screen.getByRole('button', { name: 'Check' }))
    await screen.findByText('Not quite. Listen again and try once more.')
    // The slots empty for another try.
    expect(screen.getByTestId('spelling-slots').textContent?.trim()).toBe('')
    fireEvent.click(tile('s')); fireEvent.click(tile('u')); fireEvent.click(tile('b'))
    answerSpellingTask.mockResolvedValueOnce({ understood: true, correct: false, tries_left: 0, reveal: { tiles: [2, 1, 0] } })
    fireEvent.click(screen.getByRole('button', { name: 'Check' }))
    await screen.findByText('Here is how it is spelled. Tap Next when you are ready.')
    expect(screen.getByTestId('spelling-slots').textContent).toBe('sun')
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    await screen.findByText('You spelled all the words!')
    expect(document.body.textContent ?? '').not.toMatch(SCORE_WORDS)
    expect(document.body.textContent ?? '').not.toMatch(/\d+\s*(\/|of|out of)\s*\d+/)
  })

  it('checks only when every slot is filled, and a failed check counts nothing', async () => {
    await open()
    fireEvent.click(screen.getByRole('button', { name: 'Let’s try one' }))
    const check = screen.getByRole('button', { name: 'Check' })
    expect(check).toHaveProperty('disabled', true)
    fireEvent.click(tile('p')); fireEvent.click(tile('i'))
    expect(check).toHaveProperty('disabled', true)
    fireEvent.click(tile('g'))
    expect(check).toHaveProperty('disabled', false)
    answerSpellingTask.mockRejectedValueOnce(new Error('offline'))
    fireEvent.click(check)
    await screen.findByText('That spelling could not be checked. Try again.')
    expect(screen.queryByRole('button', { name: 'Next' })).toBeNull()
  })

  it('never shows a score or says wrong, in either language', async () => {
    await i18n.changeLanguage('es')
    await open()
    for (const text of Object.values(flatten(es.k2Spelling)).concat(Object.values(flatten(en.k2Spelling)))) {
      expect(text).not.toMatch(SCORE_WORDS)
      expect(text).not.toMatch(/\b(mal|incorrect[oa]|puntos?|puntaje)\b/i)
    }
  })

  it('meets the K-2 target sizes by class contract', async () => {
    await open()
    for (const b of screen.getAllByRole('button')) {
      expect(b.className, b.textContent ?? '').toMatch(/min-h-1[46]/)
    }
  })

  it('has the same keys in English and Spanish', () => {
    expect(Object.keys(flatten(en.k2Spelling)).sort()).toEqual(Object.keys(flatten(es.k2Spelling)).sort())
    expect(Object.keys(flatten(en.k2Phonics)).sort()).toEqual(Object.keys(flatten(es.k2Phonics)).sort())
  })

  it('agrees with the server on the prompt key and the record it writes', () => {
    const builder = readFileSync(join(__dirname, '../../../homeschool-api/services/k2_practice/phonics.py'), 'utf8')
    expect(builder).toContain('"prompt": {"key": self.kind, "args": self.prompt_args if self.prompt_args is not None')
    expect(builder).toContain('SPELLING_LEVELS = ("K", "1", "2")')
    for (const kind of ['letter_for_sound', 'beginning_letter', 'ending_letter', 'sound_boxes']) {
      expect(builder).toContain(`"${kind}"`)
      expect(Object.keys((en.k2Spelling.kinds as Record<string, object>)[kind]).sort()).toEqual(['prompt', 'shown', 'watch'])
    }
  })
})

// ── Kindergarten: sounds to letters ──────────────────────────────────────────

const kTask = (key: 'letter_for_sound' | 'beginning_letter' | 'ending_letter' | 'sound_boxes'): SpellingTask => {
  switch (key) {
    case 'letter_for_sound':
      return { prompt: { key, args: { sound: 'mmm' } }, display: { kind: 'sound' as const, slots: 1 },
        tiles: ['s', 'm', 'd'], tile_sounds: ['sss', 'mmm', 'duh'] }
    case 'beginning_letter':
      return { prompt: { key, args: { word: 'sun' } }, display: { kind: 'picture' as const, icon: 'sun', slots: 1 },
        tiles: ['m', 's', 'b'], tile_sounds: ['mmm', 'sss', 'buh'] }
    case 'ending_letter':
      return { prompt: { key, args: { word: 'cat' } }, display: { kind: 'picture' as const, icon: 'cat', slots: 1 },
        tiles: ['p', 't'], tile_sounds: ['puh', 'tuh'] }
    default:
      return { prompt: { key, args: { word: 'hat' } },
        display: { kind: 'picture' as const, icon: 'hat', slots: 3, box_sounds: ['huh', 'ah', 'tuh'] },
        tiles: ['t', 'a', 'l', 'h'], tile_sounds: ['tuh', 'ah', 'lll', 'huh'] }
  }
}

const kLesson = (key: Parameters<typeof kTask>[0]): SpellingLesson => {
  const watchAnswer = key === 'sound_boxes' ? [3, 1, 0] : key === 'ending_letter' ? [1] : [1]
  const yt = kTask(key)
  const yourDisplay = { ...yt.display }
  delete yourDisplay.box_sounds
  return {
    lesson_id: 'K1', area: 'spelling', level: 'K', domain: 'k2_spelling', your_turn_tries: 2,
    watch: { ...kTask(key), answer: { tiles: watchAnswer } },
    together: [{ phase: 'together', index: 0, ...kTask(key) }],
    // "Your turn" never sends the tile sounds or a box's sound.
    your_turn: [{ phase: 'your_turn', index: 0, prompt: yt.prompt, display: yourDisplay, tiles: yt.tiles }],
  }
}

describe('Kindergarten spelling: sounds to letters, finishable by taps alone', () => {
  for (const key of ['letter_for_sound', 'beginning_letter', 'ending_letter', 'sound_boxes'] as const) {
    it(`walks ${key} with tiles and Check only, sending tile positions`, async () => {
      fetchSpellingLesson.mockResolvedValue(kLesson(key))
      const { onSpeak } = await open()
      // Watch: Bede says the answer; nothing to tap but the way on.
      const spokenWatch = onSpeak.mock.calls[0][0] as string
      expect(spokenWatch.length).toBeGreaterThan(10)
      fireEvent.click(screen.getByRole('button', { name: 'Let’s try one' }))
      const slots = key === 'sound_boxes' ? 3 : 1
      expect(screen.getByTestId('spelling-slots').children.length).toBe(slots)
      const t0 = kTask(key).tiles
      const order = key === 'sound_boxes' ? ['h', 'a', 't'] : key === 'ending_letter' ? ['t'] : key === 'beginning_letter' ? ['s'] : ['m']
      for (const letter of order) fireEvent.click(tile(letter))
      answerSpellingTask.mockResolvedValueOnce({ understood: true, correct: true })
      fireEvent.click(screen.getByRole('button', { name: 'Check' }))
      await screen.findByText('Yes, that’s the one!')
      const positions = order.map((l) => t0.indexOf(l))
      expect(answerSpellingTask).toHaveBeenCalledWith('tok', 'Sam', 'K1', 'together', 0, positions)
      fireEvent.click(screen.getByRole('button', { name: 'Next' }))
      // Your turn: no sounds on the tiles, and a shown answer says so kindly.
      onSpeak.mockClear()
      fireEvent.click(tile(t0[0]))
      expect(onSpeak).not.toHaveBeenCalled()
      expect(document.body.textContent ?? '').not.toMatch(SCORE_WORDS)
    })
  }

  it('lets a child hear each sound box by tapping it, in Together only', async () => {
    fetchSpellingLesson.mockResolvedValue(kLesson('sound_boxes'))
    const { onSpeak } = await open()
    fireEvent.click(screen.getByRole('button', { name: 'Let’s try one' }))
    fireEvent.click(screen.getByRole('button', { name: 'Hear sound 2' }))
    expect(onSpeak).toHaveBeenLastCalledWith('ah')
    fireEvent.click(tile('t'))
    // The first box now holds its letter; the other two can still be heard.
    expect(screen.queryByRole('button', { name: 'Hear sound 1' })).toBeNull()
    expect(screen.getByRole('button', { name: 'Hear sound 3' })).toBeTruthy()
  })

  it('names the picture only when there is one, and says the finished screen in kindergarten words', async () => {
    fetchSpellingLesson.mockResolvedValue(kLesson('letter_for_sound'))
    await open()
    expect(screen.queryByRole('img')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Let’s try one' }))
    fireEvent.click(tile('m'))
    answerSpellingTask.mockResolvedValueOnce({ understood: true, correct: true })
    fireEvent.click(screen.getByRole('button', { name: 'Check' }))
    await screen.findByText('Yes, that’s the one!')
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    fireEvent.click(tile('m'))
    answerSpellingTask.mockResolvedValueOnce({ understood: true, correct: false, tries_left: 0, reveal: { tiles: [1] } })
    fireEvent.click(screen.getByRole('button', { name: 'Check' }))
    await screen.findByText('Here is the letter. Tap Next when you are ready.')
    fireEvent.click(screen.getByRole('button', { name: 'Next' }))
    await screen.findByText('You found the letters for the sounds!')
    expect(document.body.textContent ?? '').not.toMatch(SCORE_WORDS)
  })

  it('has every kindergarten key in both languages, with no score or judgement words', () => {
    for (const lang of [en, es]) {
      for (const kind of ['letter_for_sound', 'beginning_letter', 'ending_letter', 'sound_boxes']) {
        const row = (lang.k2Spelling.kinds as Record<string, Record<string, string>>)[kind]
        expect(Object.keys(row).sort()).toEqual(['prompt', 'shown', 'watch'])
      }
    }
    for (const text of Object.values(flatten(es.k2Spelling.kinds)).concat(Object.values(flatten(en.k2Spelling.kinds)))) {
      expect(text).not.toMatch(SCORE_WORDS)
      expect(text).not.toMatch(/\b(mal|incorrect[oa]|puntos?|puntaje)\b/i)
    }
  })
})

describe('the end of a Sound Time round', () => {
  const phonicsDone = (level: PhonicsLesson['level']): PhonicsLesson => ({
    lesson_id: 'L', area: 'phonics', level, domain: 'cvc_blending', your_turn_tries: 2,
    watch: null, together: [], your_turn: [], spelling_offered: offered,
  })
  let offered = true
  const transport = (level: PhonicsLesson['level']) => ({
    load: vi.fn().mockResolvedValue(phonicsDone(level)), answer: vi.fn(),
  })
  beforeEach(() => { offered = true })

  it('offers spelling for grades 1 and 2 when the round can be spoken', async () => {
    const onSpell = vi.fn()
    render(<K2PhonicsPractice transport={transport('1')} onClose={vi.fn()} onSpeak={vi.fn()} onSpell={onSpell} />)
    fireEvent.click(await screen.findByTestId('phonics-spell'))
    expect(onSpell).toHaveBeenCalled()
    expect(screen.getByTestId('phonics-spell').textContent).toBe('Spell some words')
  })

  it('offers no spelling when the server does not offer it', async () => {
    offered = false
    render(<K2PhonicsPractice transport={transport('1')} onClose={vi.fn()} onSpeak={vi.fn()} onSpell={vi.fn()} />)
    await screen.findByText('You finished Sound Time!')
    expect(screen.queryByTestId('phonics-spell')).toBeNull()
  })

  it('offers spelling in kindergarten too, when the round can be spoken', async () => {
    const onSpell = vi.fn()
    render(<K2PhonicsPractice transport={transport('K')} onClose={vi.fn()} onSpeak={vi.fn()} onSpell={onSpell} />)
    fireEvent.click(await screen.findByTestId('phonics-spell'))
    expect(onSpell).toHaveBeenCalled()
  })

  it('offers no spelling without a voice, or when the caller gives none', async () => {
    for (const [level, canSpeak, onSpell] of [
      ['K', false, vi.fn()], ['2', false, vi.fn()], ['2', true, undefined],
    ] as const) {
      render(<K2PhonicsPractice transport={transport(level)} onClose={vi.fn()} onSpeak={vi.fn()}
        canSpeak={canSpeak} onSpell={onSpell} />)
      await screen.findByText('You finished Sound Time!')
      expect(screen.queryByTestId('phonics-spell'), `${level} ${canSpeak}`).toBeNull()
      cleanup()
    }
  })

  it("is wired in the chat with Bede's voice and only when Bede can speak", () => {
    const chat = readFileSync(join(__dirname, 'SocraticChat.tsx'), 'utf8')
    expect(chat).toMatch(/onSpell=\{roundsSpeak \? \(\) => \{ stopSpeech\(\); setShowPhonics\(false\); setShowSpelling\(true\) \} : undefined\}/)
    const block = chat.slice(chat.indexOf('<K2SpellingPractice'), chat.indexOf('/>', chat.indexOf('<K2SpellingPractice')))
    expect(block).toContain('transport={spellingTransport(token, sessionConfig.student_name)}')
    expect(block).toContain('onSpeak={roundsSpeak ? speakInBedesVoice : undefined}')
    expect(chat).toMatch(/const practiceOpen = showPhonics \|\| showSpelling \|\|/)
  })
})

function flatten(obj: object, prefix = ''): Record<string, string> {
  const out: Record<string, string> = {}
  for (const [k, v] of Object.entries(obj)) {
    if (typeof v === 'string') out[prefix + k] = v
    else Object.assign(out, flatten(v as object, `${prefix}${k}.`))
  }
  return out
}
