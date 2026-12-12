/**
 * Every feature speaks in Bede's own voice, or not at all (owner direction
 * 2026-11-18; docs/DECISIONS.md, the beta voice decision).
 *
 * Bede's voice is `useTextToSpeech`: the server's /tutor/speak. A line it
 * cannot speak is silent. The browser's own speech engine is not Bede's
 * voice, and it is what made Number Time and Sound Time sound unlike Bede,
 * so NO shipped file in the app or the demo may use it, the hooks included,
 * and only the hook (and the demo api it calls) may request /tutor/speak.
 *
 * And in the chat, every practice screen that speaks (Map Practice, Sound
 * Time, Number Time, and any added later) is handed the one Bede-voice
 * callback, so a new screen cannot be wired to a different one by accident.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const ROOTS = [resolve(__dirname), resolve(__dirname, '../../demo/src')]
const ALLOWED = new Set(['useTextToSpeech.ts', join('hooks', 'useTextToSpeech.ts')])
const DIRECT_SPEECH = /new\s+SpeechSynthesisUtterance|speechSynthesis\.speak\s*\(/
// The voice request itself: the app's hook, and the demo's api.ts that its hook calls.
const SPEAK_ROUTE = /['"`][^'"`]*\/tutor\/speak['"`]/
const SPEAK_ROUTE_ALLOWED = new Set([...ALLOWED, 'api.ts'])

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'node_modules' ? [] : sourceFiles(path)
    return /\.(ts|tsx)$/.test(name) && !/\.test\.(ts|tsx)$/.test(name) ? [path] : []
  })
}

describe("Bede's voice is the only voice", () => {
  it('no shipped file speaks through the browser, not even the voice hooks', () => {
    const offenders = ROOTS.flatMap((root) => sourceFiles(root)
      .filter((path) => DIRECT_SPEECH.test(readFileSync(path, 'utf8')))
      .map((path) => relative(resolve(__dirname, '../..'), path)))
    expect(offenders).toEqual([])
  })

  it('only the tone engine makes sound of its own: no other shipped file builds a tone', () => {
    // Ear Training plays short pure tones the browser generates itself
    // (utils/toneEngine.ts, owner direction 2026-12-11). That is not a voice,
    // and it is the ONE place an oscillator may be made. The two voice
    // recorders use an AudioContext to CAPTURE the microphone, never to play.
    const MAKES_SOUND = /createOscillator|new\s+OscillatorNode|createBufferSource|createConstantSource/
    const CONTEXT = /new\s+(?:window\.)?(?:webkit)?AudioContext|new\s+Ctor\b|\.AudioContext\b|webkitAudioContext/
    const TONES = new Set(['toneEngine.ts', join('utils', 'toneEngine.ts')])
    const RECORDERS = new Set(['useVoiceRecorder.ts', 'useHybridVoiceInput.ts', join('hooks', 'useVoiceRecorder.ts'), join('hooks', 'useHybridVoiceInput.ts')])
    const makers: string[] = []
    const contexts: string[] = []
    for (const root of ROOTS) {
      for (const path of sourceFiles(root)) {
        const rel = relative(root, path)
        const text = readFileSync(path, 'utf8')
        if (!TONES.has(rel) && MAKES_SOUND.test(text)) makers.push(relative(resolve(__dirname, '../..'), path))
        if (!TONES.has(rel) && !RECORDERS.has(rel) && CONTEXT.test(text)) contexts.push(relative(resolve(__dirname, '../..'), path))
      }
    }
    expect(makers).toEqual([])
    expect(contexts).toEqual([])
    // The engine really is where it is allowed, in both apps, and not vacuous.
    for (const root of ROOTS) {
      const engine = sourceFiles(root).find((p) => TONES.has(relative(root, p)))
      expect(engine, `no toneEngine.ts under ${root}`).toBeTruthy()
      expect(MAKES_SOUND.test(readFileSync(engine as string, 'utf8'))).toBe(true)
    }
    expect(MAKES_SOUND.test('ctx.createOscillator()')).toBe(true)
    expect(CONTEXT.test('new AudioContext()')).toBe(true)
    // The recorders never play: nothing in them makes a sound.
    for (const root of ROOTS) {
      for (const path of sourceFiles(root).filter((p) => RECORDERS.has(relative(root, p)))) {
        expect(/createOscillator|createBufferSource/.test(readFileSync(path, 'utf8')), path).toBe(false)
      }
    }
  })

  it('the scan reaches both apps and recognises browser speech, so it is not vacuous', () => {
    for (const root of ROOTS) {
      const files = sourceFiles(root)
      expect(files.some((path) => ALLOWED.has(relative(root, path))), `no useTextToSpeech.ts under ${root}`).toBe(true)
      expect(files.length).toBeGreaterThan(20)
    }
    expect(DIRECT_SPEECH.test('const u = new SpeechSynthesisUtterance(text)')).toBe(true)
    expect(DIRECT_SPEECH.test('window.speechSynthesis.speak(u)')).toBe(true)
  })

  it('only the voice hook (and the demo api it calls) requests /tutor/speak', () => {
    const offenders = ROOTS.flatMap((root) => sourceFiles(root)
      .filter((path) => !SPEAK_ROUTE_ALLOWED.has(relative(root, path)))
      .filter((path) => SPEAK_ROUTE.test(readFileSync(path, 'utf8')))
      .map((path) => relative(resolve(__dirname, '../..'), path)))
    expect(offenders).toEqual([])
  })

  it("the child's voice speed changes playback only, in the voice hook, with Bede's pitch kept", () => {
    // Speed is a playback-rate multiplier on Bede's own audio (useVoiceSpeed),
    // never a second voice or a changed pitch. Only the hook sets a rate,
    // through applyVoiceRate, which keeps pitch, and it applies it after the
    // line's source is set (loading a source resets the rate).
    const RATE = /\.(?:default)?[pP]laybackRate\s*=(?!=)/
    // Both apps: the demo's voice hook carries the same rate (its own copy of
    // useVoiceSpeed), and nothing else in either may set one.
    const offenders = ROOTS.flatMap((root) => sourceFiles(root)
      .filter((path) => !ALLOWED.has(relative(root, path)))
      .filter((path) => RATE.test(readFileSync(path, 'utf8')))
      .map((path) => relative(resolve(__dirname, '../..'), path)))
    expect(offenders).toEqual([])
    for (const hookPath of [resolve(__dirname, 'hooks/useTextToSpeech.ts'), resolve(__dirname, '../../demo/src/useTextToSpeech.ts')]) {
      const hook = readFileSync(hookPath, 'utf8')
      expect(hook, hookPath).toMatch(/el\.preservesPitch = true/)
      expect(hook, hookPath).toMatch(/el\.webkitPreservesPitch = true/)
      expect(hook, hookPath).toMatch(/audio\.src = url\n\s+applyVoiceRate\(audio\)\n\s+audio\.play\(\)/)
    }
    expect(RATE.test('el.playbackRate = rate')).toBe(true)
  })

  it("a reply is spoken while it streams, in both apps, through the voice hook's one playback path", () => {
    // Owner direction 2026-11-30: the chat feeds each streamed chunk to the
    // hook's openSpeechStream instead of speaking the joined turn at its end.
    // Every streamed piece still plays through playPiece (the rate after the
    // source, pitch kept), and a practice round still silences the turn.
    const chats = [
      readFileSync(resolve(__dirname, 'components/SocraticChat.tsx'), 'utf8'),
      readFileSync(resolve(__dirname, '../../demo/src/App.tsx'), 'utf8'),
    ]
    for (const chat of chats) {
      expect(chat).toMatch(/voice\?\.push\(chunk\.content\)/)
      expect(chat).toMatch(/voice\?\.end\(\)/)
      expect(chat).not.toMatch(/speak\(speechSegments\.join/)
    }
    expect(chats[0]).toMatch(/let voice: SpeechStream \| null = ttsEnabled \? openSpeechStream\(\) : null/)
    expect(chats[0]).toMatch(/if \(openedPracticeRound && voice\) \{[\s\S]*?voice = null\n\s+stopSpeech\(\)/)
    expect(chats[1]).toMatch(/let voice: SpeechStream \| null = ttsEnabled && !practiceOpen \? openSpeechStream\(\) : null/)
    for (const hookPath of [resolve(__dirname, 'hooks/useTextToSpeech.ts'), resolve(__dirname, '../../demo/src/useTextToSpeech.ts')]) {
      const hook = readFileSync(hookPath, 'utf8')
      expect(hook, hookPath).toMatch(/enqueue\(chunker\.push\(text\), gen\)/)
      // pump() is the one place queued pieces play, and it plays them with playPiece.
      expect(hook, hookPath).toMatch(/const pump = useCallback[\s\S]*?await playPiece\(/)
      expect((hook.match(/await playPiece\(/g) ?? []).length, hookPath).toBe(1)
      expect(hook, hookPath).toMatch(/stripSpokenMarkers\(t\)/)
    }
  })

  it("every speaking screen in the chat is handed Bede's voice and nothing else", () => {
    const chat = readFileSync(resolve(__dirname, 'components/SocraticChat.tsx'), 'utf8')
    const props = [...chat.matchAll(/onSpeak=\{([^}]*)\}/g)].map((m) => m[1].trim())
    expect(props.length).toBeGreaterThanOrEqual(3)
    for (const value of props) expect(value).toBe('roundsSpeak ? speakInBedesVoice : undefined')
  })

  it('a round asks for ear-only questions only when Bede can actually speak them', () => {
    const chat = readFileSync(resolve(__dirname, 'components/SocraticChat.tsx'), 'utf8')
    const props = [...chat.matchAll(/canSpeak=\{([^}]*)\}/g)].map((m) => m[1].trim())
    expect(props.length).toBeGreaterThanOrEqual(2)
    for (const value of props) expect(value).toBe('roundCanSpeak')
    expect(chat).toMatch(/const roundsSpeak = ttsEnabled && voiceCanSpeak === true/)
    expect(chat).toMatch(/const roundCanSpeak = !ttsEnabled \? false : voiceCanSpeak/)
  })

  it("Orator's Studio speaks only the passage's own lines, never the child's words", () => {
    // Bede reads the other parts of a scene (and a turn on request) in Bede's
    // voice. Every call goes through one function, and what it speaks is a
    // turn of the passage the server sent: never `attempt` (what the child
    // said or typed), and never the comparison.
    const src = readFileSync(resolve(__dirname, 'components', 'OratorsStudio.tsx'), 'utf8')
    const calls = [...src.matchAll(/onSpeak(?:Ref\.current)?\??\.?\(([^)]*\)?)\)/g)].map((m) => m[1].trim())
    expect(calls).toEqual(['turnText(target)'])
    expect(src).toMatch(/const target = passage\?\.turns\[index\]/)
    expect(src).toMatch(/export function turnText\(turn: StudioTurn\): string \{\n\s+return turn\.lines\.join\(' '\)\n\}/)
    expect(src).not.toMatch(/speechSynthesis|\/tutor\/speak/)
    const chat = readFileSync(resolve(__dirname, 'components/SocraticChat.tsx'), 'utf8')
    expect(chat).toMatch(/<OratorsStudio[\s\S]*?onSpeak=\{roundsSpeak \? speakInBedesVoice : undefined\}/)
  })

  it('a round only ever speaks its own fixed lines, never what the child chose', () => {
    // Everything a round hands to onSpeak: the line on screen, translated
    // feedback, or a fixed sound the server wrote into the lesson. Never the
    // `choice` the child tapped or anything they said. Letter Time's
    // `howLine` is the stroke-by-stroke description built from the server's
    // stroke data, and it has nothing of the child's to speak at all.
    // The spelling step's feedback lines are fixed translations chosen once per
    // render (`rightLine`, `shownLine`, `againLine`), never the child's tiles.
    const allowed = new Set(['line', 'sound', "g.sound ?? ''", "display.word ?? ''", 'howLine',
      'rightLine', 'shownLine', 'againLine', 'boxSound'])
    for (const name of ['K2PhonicsPractice.tsx', 'K2SpellingPractice.tsx', 'K2MathPractice.tsx', 'K2HandwritingPractice.tsx']) {
      const src = readFileSync(resolve(__dirname, 'components', name), 'utf8')
      const args = [...src.matchAll(/speakRef\.current\?\.\(([^)]*\)?)\)/g)].map((m) => m[1].trim())
      expect(args.length, name).toBeGreaterThan(2)
      for (const arg of args) {
        expect(allowed.has(arg) || /^t\('k2(Phonics|Spelling|Math|Handwriting)\.[a-zA-Z]+'\)$/.test(arg), `${name} speaks ${arg}`).toBe(true)
      }
    }
  })

  it('Reasoning Practice speaks only its own server-written lines, never the choice tapped', () => {
    // `line` is the question's own lines and question (spokenText), and
    // `revealLine` the fixed "here it is" plus the server's reason.
    const src = readFileSync(resolve(__dirname, 'components', 'LogicPractice.tsx'), 'utf8')
    const args = [...src.matchAll(/speakRef\.current\?\.\(([^)]*\)?)\)/g)].map((m) => m[1].trim())
    expect(args.length).toBeGreaterThan(2)
    for (const arg of args) {
      expect(['line', 'revealLine'].includes(arg) || /^t\('logicPractice\.[a-zA-Z]+'\)$/.test(arg), `speaks ${arg}`).toBe(true)
    }
    expect(src).toMatch(/const revealLine = `\$\{t\('logicPractice\.shown'\)\} \$\{result\.reveal\.why\}`/)
    expect(src).toMatch(/return \[\.\.\.task\.lines, task\.question\]\.join\(' '\)/)
    expect(src).not.toMatch(/speechSynthesis|\/tutor\/speak/)
    const chat = readFileSync(resolve(__dirname, 'components/SocraticChat.tsx'), 'utf8')
    expect(chat).toMatch(/<LogicPractice[\s\S]*?onSpeak=\{roundsSpeak \? speakInBedesVoice : undefined\}/)
  })

  it('Music Practice speaks only its own server-written lines, never the choice tapped, and never as music', () => {
    const src = readFileSync(resolve(__dirname, 'components', 'MusicPractice.tsx'), 'utf8')
    const args = [...src.matchAll(/speakRef\.current\?\.\(([^)]*\)?)\)/g)].map((m) => m[1].trim())
    expect(args.length).toBeGreaterThan(2)
    for (const arg of args) {
      expect(['line', 'revealLine'].includes(arg) || /^t\('musicPractice\.[a-zA-Z]+'\)$/.test(arg), `speaks ${arg}`).toBe(true)
    }
    expect(src).toMatch(/const revealLine = `\$\{t\('musicPractice\.shown'\)\} \$\{result\.reveal\.why\}`/)
    expect(src).toMatch(/return \[\.\.\.task\.lines, task\.question\]\.join\(' '\)/)
    expect(src).not.toMatch(/speechSynthesis|\/tutor\/speak/)
    // No audio of its own: no Web Audio, no media element, no tone.
    for (const name of ['MusicPractice.tsx', 'MusicStaff.tsx', 'MusicKeyboard.tsx', 'MusicFigure.tsx']) {
      expect(readFileSync(resolve(__dirname, 'components', name), 'utf8'), name)
        .not.toMatch(/AudioContext|createOscillator|new Audio\(|<audio|speechSynthesis/)
    }
    const chat = readFileSync(resolve(__dirname, 'components/SocraticChat.tsx'), 'utf8')
    expect(chat).toMatch(/<MusicPractice[\s\S]*?onSpeak=\{roundsSpeak \? speakInBedesVoice : undefined\}/)
  })
  it('Instrument Practice speaks only its own server-written lines, never the keys played, and makes no audio of its own', () => {
    const src = readFileSync(resolve(__dirname, 'components', 'InstrumentPractice.tsx'), 'utf8')
    const args = [...src.matchAll(/speakRef\.current\?\.\(([^)]*\)?)\)/g)].map((m) => m[1].trim())
    expect(args.length).toBeGreaterThan(2)
    for (const arg of args) {
      expect(['line', 'revealLine'].includes(arg) || /^t\('instrumentPractice\.[a-zA-Z]+'\)$/.test(arg), `speaks ${arg}`).toBe(true)
    }
    expect(src).toMatch(/const revealLine = `\$\{t\('instrumentPractice\.shown'\)\} \$\{result\.reveal\.why\}`/)
    expect(src).toMatch(/return \[\.\.\.task\.lines, task\.question\]\.join\(' '\)/)
    expect(src).not.toMatch(/speechSynthesis|\/tutor\/speak/)
    // The tone engine is the only sound, through its one adapter: no Web Audio here.
    for (const name of ['InstrumentPractice.tsx', 'MusicKeyboard.tsx', 'MusicStaff.tsx']) {
      expect(readFileSync(resolve(__dirname, 'components', name), 'utf8'), name)
        .not.toMatch(/AudioContext|createOscillator|new Audio\(|<audio|speechSynthesis|getUserMedia|MediaRecorder/)
    }
    const chat = readFileSync(resolve(__dirname, 'components/SocraticChat.tsx'), 'utf8')
    expect(chat).toMatch(/<InstrumentPractice[\s\S]*?onSpeak=\{roundsSpeak \? speakInBedesVoice : undefined\}/)
    expect(chat).toMatch(/<InstrumentPractice[\s\S]*?voice=\{toneVoice\}/)
  })
})
