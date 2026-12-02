/**
 * What a child is told about the microphone, in both apps and both locales
 * (owner's iPhone test, 2026-12-02: "the error message isn't human friendly
 * and long, not simple"). Every message is short, plain and never blames the
 * child; a press that ended before the mic was listening says so rather than
 * "talk closer"; and the screen says Talk now only once the mic listens.
 */
import { readFileSync } from 'node:fs'
import { join } from 'node:path'
import { describe, expect, it } from 'vitest'

type Locale = Record<string, Record<string, string>>
const root = join(__dirname, '..', '..')
const load = (p: string): Locale => JSON.parse(readFileSync(join(root, p), 'utf8'))
const BLOCKS = [
  { app: 'demo', ns: 'chatScreen', en: load('demo/src/i18n/locales/en.json'), es: load('demo/src/i18n/locales/es.json'), src: 'demo/src/App.tsx' },
  { app: 'app', ns: 'chat', en: load('homeschool-tutor/src/i18n/locales/en.json'), es: load('homeschool-tutor/src/i18n/locales/es.json'), src: 'homeschool-tutor/src/components/SocraticChat.tsx' },
]
// One key per MicError (useHybridVoiceInput.ts), plus the two lines the
// microphone itself shows and the two voice-mode notices.
const ERROR_KEYS: Record<string, string> = {
  'permission-denied': 'micPermissionDenied',
  'no-speech-heard': 'micNoSpeechHeard',
  network: 'micNetworkUnavailable',
  'mic-not-ready': 'micNotReady',
  unavailable: 'micUnavailable',
}
const KEYS = [...Object.values(ERROR_KEYS), 'micGettingReady', 'micHoldListening', 'placeholderHoldListening', 'voiceModeFallbackMessage', 'voiceModeStoodDown']

describe('microphone messages a child sees', () => {
  for (const b of BLOCKS) {
    for (const lang of ['en', 'es'] as const) {
      it(`${b.app} ${lang}: every message exists, is short, and blames nobody`, () => {
        for (const key of KEYS) {
          const text = b[lang][b.ns][key]
          expect(text, key).toBeTruthy()
          expect(text.length, `${key}: ${text}`).toBeLessThanOrEqual(90)
          expect(text.split(/[.!?]\s/).length, key).toBeLessThanOrEqual(2)
          expect(text, key).not.toMatch(/—|closer|wrong|cerca|anda mal/i)
        }
      })
    }
    it(`${b.app}: each kind of mic trouble maps to its own message`, () => {
      const src = readFileSync(join(root, b.src), 'utf8')
      for (const [error, key] of Object.entries(ERROR_KEYS)) {
        if (error === 'unavailable') continue // the fallthrough
        expect(src, error).toContain(`micError === '${error}' ? '${b.ns}.${key}'`)
      }
    })
    it(`${b.app}: says Talk now only once the mic is listening`, () => {
      expect(b.en[b.ns].micHoldListening).toMatch(/^Talk now/)
      expect(b.es[b.ns].micHoldListening).toMatch(/^Habla ahora/)
      expect(b.en[b.ns].micNotReady).toContain('Talk now')
      expect(b.es[b.ns].micNotReady).toContain('Habla ahora')
      const src = readFileSync(join(root, b.src), 'utf8')
      expect(src).toContain(`isMicLive ? '${b.ns}.placeholderHoldListening' : '${b.ns}.micGettingReady'`)
    })
  }
  it('the two apps tell the child the same thing, apart from who can fix a blocked mic', () => {
    for (const lang of ['en', 'es'] as const) {
      for (const key of KEYS.filter((k) => k !== 'micPermissionDenied')) {
        expect(BLOCKS[0][lang].chatScreen[key], `${lang} ${key}`).toBe(BLOCKS[1][lang].chat[key])
      }
    }
  })
})
