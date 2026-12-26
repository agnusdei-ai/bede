/**
 * The demo's voice speed control is the app's (owner direction 2026-11-30),
 * not a second copy that drifts. The hook is the app's file byte for byte;
 * the control is the app's file with only its two imports pointing at the
 * demo's own modules; the voice hook applies the rate exactly as the app's
 * does, on every piece of a line. Change the app's file, then mirror it;
 * this fails until the two agree.
 */
import { readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

import appEn from '../../homeschool-tutor/src/i18n/locales/en.json'
import appEs from '../../homeschool-tutor/src/i18n/locales/es.json'
import demoEn from './i18n/locales/en.json'
import demoEs from './i18n/locales/es.json'
import { MORE_ITEM_ATTR } from './moreMenuItem'
import * as demoSpeed from './useVoiceSpeed'

const app = resolve(__dirname, '../../homeschool-tutor/src')
const demo = __dirname
const read = (root: string, path: string) => readFileSync(join(root, path), 'utf8')

const CONTROL_SUBS: [string, string][] = [
  ["from './MoreMenu'", "from './moreMenuItem'"],
  ["from '../hooks/useVoiceSpeed'", "from './useVoiceSpeed'"],
]
const apply = (source: string, subs: [string, string][]) => subs.reduce((s, [a, b]) => s.split(a).join(b), source)

/** The applyVoiceRate function, comment and all, as it appears in a file. */
function applyVoiceRateBlock(source: string): string {
  const start = source.indexOf("/**\n * Plays Bede's line at the child's chosen speed")
  const end = source.indexOf('\n}\n', source.indexOf('export function applyVoiceRate'))
  expect(start).toBeGreaterThan(-1)
  expect(end).toBeGreaterThan(start)
  return source.slice(start, end + 3)
}

describe("the demo's voice speed mirrors the household app", () => {
  it('the hook is the app hook, byte for byte', () => {
    expect(read(demo, 'useVoiceSpeed.ts')).toBe(read(app, 'hooks/useVoiceSpeed.ts'))
  })

  it('the control is the app control with only its imports changed', () => {
    const appControl = read(app, 'components/VoiceSpeedControl.tsx')
    for (const [a] of CONTROL_SUBS) expect(appControl).toContain(a)
    expect(read(demo, 'VoiceSpeedControl.tsx')).toBe(apply(appControl, CONTROL_SUBS))
    // Only the app's source is read, never imported: the demo's CI job has
    // no app packages installed.
    expect(read(app, 'components/MoreMenu.tsx')).toContain(`export const MORE_ITEM_ATTR = '${MORE_ITEM_ATTR}'`)
  })

  it('offers the same three speeds at the same rates, stored under the same key', () => {
    // The hook file is the app's byte for byte (above), so these values are
    // the app's too; pinned here so a change to them is a decision.
    expect(demoSpeed.VOICE_SPEEDS).toEqual(['slow', 'normal', 'faster'])
    expect(demoSpeed.VOICE_SPEED_RATES).toEqual({ slow: 0.5, normal: 1, faster: 1.5 })
    expect(demoSpeed.VOICE_SPEED_STORAGE_KEY).toBe('bede-voice-speed')
    expect(demoSpeed.DEFAULT_VOICE_SPEED).toBe('normal')
    expect(read(app, 'hooks/useVoiceSpeed.ts')).toContain('slow: 0.5,\n  normal: 1,\n  faster: 1.5,')
  })

  it('speaks the same words in both locales', () => {
    expect(demoEn.voiceSpeed).toEqual(appEn.voiceSpeed)
    expect(demoEs.voiceSpeed).toEqual(appEs.voiceSpeed)
  })

  it('the voice hook applies the rate as the app does: after src, on every piece, and mid-line', () => {
    const demoHook = read(demo, 'useTextToSpeech.ts')
    const appHook = read(app, 'hooks/useTextToSpeech.ts')
    expect(applyVoiceRateBlock(demoHook)).toBe(applyVoiceRateBlock(appHook))
    // Every piece of a line plays through playPiece, which sets the rate
    // right after the piece's source.
    expect(demoHook).toMatch(/audio\.src = url\n\s+applyVoiceRate\(audio\)\n\s+audio\.play\(\)/)
    // A whole line and a reply still streaming feed the same queue, and every
    // queued piece is played by pump() through playPiece.
    expect(demoHook).toMatch(/enqueue\(splitForSpeech\(clean\), myGeneration\)/)
    expect(demoHook).toMatch(/enqueue\(chunker\.push\(text\), gen\)/)
    expect(demoHook).toMatch(/const pump = useCallback[\s\S]*await playPiece\(blob, myGeneration, piece\.index, ahead\)/)
    // A change while Bede is speaking applies to the line already playing.
    expect(demoHook).toContain(
      'const onSpeedChange = () => { if (audioRef.current) applyVoiceRate(audioRef.current) }\n' +
      '    window.addEventListener(VOICE_SPEED_CHANGE_EVENT, onSpeedChange)',
    )
  })

  it('the control shows only while Bede can speak and is not muted', () => {
    const chat = read(demo, 'App.tsx')
    expect(chat).toContain('{voiceCanSpeak && ttsEnabled && <VoiceSpeedControl />}')
    expect(chat).toMatch(/fetchVoiceAvailable\(token\)\.then\(\(ok\) => \{ if \(live\) setVoiceCanSpeak\(ok\) \}\)/)
    // Inside the More menu, beside the theme, as in the app.
    const menu = chat.slice(chat.indexOf('<MoreMenu label='), chat.indexOf('</MoreMenu>'))
    expect(menu).toContain('<VoiceSpeedControl />')
  })
})
