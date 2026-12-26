/**
 * Orator's Studio in the public demo (owner direction 2026-12-03) is the
 * household app's screen and entry button, not a second version of them.
 * Only import paths differ. And, as the owner asked, it speaks only in Bede's
 * own voice: the other parts of a scene are read through the demo's one
 * Bede-voice callback (the same as Number Time's), and only when that voice
 * can actually speak; otherwise they are on screen.
 */
import { readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const app = resolve(__dirname, '../../homeschool-tutor/src')
const demo = __dirname
const read = (root: string, path: string) => readFileSync(join(root, path), 'utf8')

describe("demo Orator's Studio mirrors the household app", () => {
  it('the screen, the entry button, the aids and the wire types match byte for byte but for imports', () => {
    expect(read(demo, 'OratorsStudio.tsx')).toBe(read(app, 'components/OratorsStudio.tsx')
      .replace("'../hooks/useHybridVoiceInput'", "'./useHybridVoiceInput'")
      .replace("'../services/oratorsStudioTypes'", "'./oratorsStudioTypes'")
      .replace("'../utils/oratorAids'", "'./oratorAids'"))
    expect(read(demo, 'OratorsStudioEntry.tsx')).toBe(read(app, 'components/OratorsStudioEntry.tsx')
      .replace("'../services/oratorsStudioApi'", "'./oratorsStudioApi'")
      .replace("'../utils/lessonHeaderLayout'", "'./lessonHeaderLayout'"))
    expect(read(demo, 'oratorAids.ts')).toBe(read(app, 'utils/oratorAids.ts'))
    expect(read(demo, 'oratorsStudioTypes.ts')).toBe(read(app, 'services/oratorsStudioTypes.ts'))
  })

  it("carries the same studio art in both apps, from each app's own files", () => {
    expect(read(demo, 'StudioArt.tsx')).toBe(read(app, 'components/StudioArt.tsx'))
    for (const file of ['shakespeare-pencil.webp', 'essay-studio-art.svg']) {
      expect(readFileSync(resolve(demo, '../public', file)).equals(readFileSync(resolve(app, '../public', file))), file).toBe(true)
    }
    // Shown on the studios' first screens, and nothing is fetched from elsewhere.
    expect(read(app, 'components/OratorsStudio.tsx')).toContain('<ShakespeareArt />')
    expect(read(app, 'components/EssayStudio.tsx')).toContain('<EssayArt />')
    expect(read(app, 'components/StudioArt.tsx')).not.toMatch(/https?:\/\//)
  })

  it('carries the same words in both languages', () => {
    for (const lang of ['en', 'es']) {
      const appCopy = JSON.parse(read(app, `i18n/locales/${lang}.json`))
      const demoCopy = JSON.parse(read(demo, `i18n/locales/${lang}.json`))
      expect(demoCopy.oratorsStudio).toEqual(appCopy.oratorsStudio)
    }
  })

  it("speaks only in Bede's own voice, and only when that voice can speak", () => {
    const demoApp = read(demo, 'App.tsx')
    const at = demoApp.indexOf('<OratorsStudio\n')
    expect(at).toBeGreaterThan(-1)
    const block = demoApp.slice(at, demoApp.indexOf('/>', at))
    expect(block).toContain('onSpeak={voiceCanSpeak && ttsEnabled ? speakNumberTime : undefined}')
    // speakNumberTime is the demo's Bede-voice callback: useTextToSpeech's
    // speak, the server's /tutor/speak, never the browser's voice.
    expect(demoApp).toMatch(/const speakNumberTime = useCallback\(\(text: string\) => \{ stopSpeech\(\); speak\(text\) \}/)
    expect(demoApp).toMatch(/const \{ speak, openSpeechStream, stop: stopSpeech, isSpeaking \} = useTextToSpeech\(/)
    // The screen's one speech call is a turn of the passage, never the visitor's words.
    const screen = read(demo, 'OratorsStudio.tsx')
    const calls = [...screen.matchAll(/onSpeak(?:Ref\.current)?\??\.?\(([^)]*\)?)\)/g)].map((m) => m[1].trim())
    expect(calls).toEqual(['turnText(target)'])
    expect(screen).not.toMatch(/speechSynthesis|\/tutor\/speak/)
  })

  it('records nothing: the demo transport never posts a rehearsal', () => {
    const api = read(demo, 'api.ts')
    const at = api.indexOf('export function demoOratorTransport')
    const body = api.slice(at, api.indexOf('\n}\n', at))
    expect(body).toContain("finish: async () => ({ recorded: false })")
    expect(api).not.toMatch(/orators-studio\/demo[^'`]*rehearsals/)
  })

  it('is reachable from the top bar, the More menu and Bede\'s invitation card', () => {
    const demoApp = read(demo, 'App.tsx')
    expect(demoApp).toMatch(/<div className=\{ORATOR_SLOT_CLASS\}>\s*<OratorsStudioEntry/)
    expect(demoApp).toMatch(/<div className=\{ORATOR_MENU_SLOT_CLASS\}>\s*<OratorsStudioEntry\s+variant="menu"/)
    // Beside Essay Studio: the Orator slot follows the Essay slot in the bar.
    expect(demoApp.indexOf('<div className={ORATOR_SLOT_CLASS}>')).toBeGreaterThan(demoApp.indexOf('<div className={ESSAY_SLOT_CLASS}>'))
    expect(demoApp).toMatch(/msg\.tool === 'invite_orators_studio' && onOpenOrator/)
    expect(demoApp).toMatch(/chunk\.tool !== 'invite_orators_studio' && isDuplicateUtterance/)
  })
})
