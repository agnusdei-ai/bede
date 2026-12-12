import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { readFileSync, readdirSync, statSync } from 'node:fs'
import { join, resolve } from 'node:path'
import {
  __test, GESTURE_WINDOW_MS, MAX_GAIN, MAX_HZ, MAX_SEQUENCE_STEPS, MAX_TONE_MS, MIN_HZ, MIN_TONE_MS, PEAK_GAIN,
  midiHz, noteHz, noteMidi, playSequence, playTone, setVoiceGuard, stopAllTones, toneSupported,
} from './toneEngine'

/** An AudioContext that plays nothing and writes down everything it is told. */
class FakeParam {
  events: Array<{ kind: string; value: number; time: number }> = []
  setValueAtTime(value: number, time: number) { this.events.push({ kind: 'set', value, time }) }
  linearRampToValueAtTime(value: number, time: number) { this.events.push({ kind: 'ramp', value, time }) }
  setTargetAtTime(value: number, time: number) { this.events.push({ kind: 'target', value, time }) }
  cancelScheduledValues(time: number) { this.events.push({ kind: 'cancel', value: 0, time }) }
}
class FakeNode {
  connected: unknown[] = []
  connect(to: unknown) { this.connected.push(to) }
  disconnect() { this.connected = [] }
}
class FakeOsc extends FakeNode {
  type = ''
  frequency = new FakeParam()
  startedAt: number | null = null
  stoppedAt: number | null = null
  onended: (() => void) | null = null
  start(t: number) { this.startedAt = t }
  stop(t: number) { this.stoppedAt = t }
}
class FakeGain extends FakeNode { gain = new FakeParam() }
class FakeContext {
  currentTime = 10
  state: string
  destination = { name: 'destination' }
  oscillators: FakeOsc[] = []
  gains: FakeGain[] = []
  resumed = 0
  constructor(state = 'running') { this.state = state }
  resume() { this.resumed += 1; this.state = 'running'; return Promise.resolve() }
  createOscillator() { const o = new FakeOsc(); this.oscillators.push(o); return o }
  createGain() { const g = new FakeGain(); this.gains.push(g); return g }
}

let fake: FakeContext
let now = 0
function install(state = 'running') {
  fake = new FakeContext(state)
  __test.reset({ factory: () => fake as never, clock: () => now })
}
const tap = () => { __test.noteGesture() }

beforeEach(() => { vi.useFakeTimers(); now = 5000; install() })
afterEach(() => { vi.useRealTimers(); __test.reset() })

describe('pitch is equal tempered, A4 = 440 Hz', () => {
  it('names map to the table', () => {
    const table: Record<string, number> = {
      A4: 440, C4: 261.6256, D4: 293.6648, E4: 329.6276, F4: 349.2282, G4: 391.9954, B4: 493.8833,
      C5: 523.2511, A3: 220, C6: 1046.5023, 'F#4': 369.9944, Bb3: 233.0819,
    }
    for (const [name, hz] of Object.entries(table)) expect(noteHz(name), name).toBeCloseTo(hz, 3)
  })
  it('an octave doubles and a semitone is the twelfth root of two', () => {
    expect(noteHz('C5') / noteHz('C4')).toBeCloseTo(2, 10)
    expect(midiHz(70) / midiHz(69)).toBeCloseTo(Math.pow(2, 1 / 12), 10)
    expect(noteMidi('C4')).toBe(60)
    expect(noteMidi('A4')).toBe(69)
  })
  it('anything that is not a note name is NaN, never a guess', () => {
    for (const bad of ['', 'H4', 'C', '4', 'C44', 'hello']) expect(noteHz(bad), bad).toBeNaN()
  })
})

describe('nothing plays without a tap', () => {
  it('no gesture: no sound and nothing scheduled', async () => {
    const result = await playTone(440, 400)
    expect(result).toEqual({ ok: false, reason: 'no-gesture' })
    expect(fake.oscillators).toHaveLength(0)
  })
  it('a tap lets one tone start, and it goes stale after the window', async () => {
    tap()
    const first = playTone(440, 400)
    await vi.advanceTimersByTimeAsync(1000)
    expect((await first).ok).toBe(true)
    now += GESTURE_WINDOW_MS + 1
    expect(await playTone(440, 400)).toEqual({ ok: false, reason: 'no-gesture' })
  })
  it('a real pointerdown on the page counts as a tap', async () => {
    window.dispatchEvent(new Event('pointerdown'))
    // The listener uses the engine clock, which the test pinned.
    const p = playTone(440, 400)
    await vi.advanceTimersByTimeAsync(1000)
    expect((await p).ok).toBe(true)
  })
})

describe('exactly the planned tones are scheduled', () => {
  it('each step is one oscillator at its frequency, in order, with no overlap', async () => {
    tap()
    const steps = [{ hz: noteHz('C4'), ms: 500, gapMs: 100 }, { hz: noteHz('E4'), ms: 300, gapMs: 100 }, { hz: noteHz('G4'), ms: 700 }]
    const done = playSequence(steps)
    await vi.advanceTimersByTimeAsync(3000)
    expect(await done).toEqual({ ok: true, status: 'finished' })
    expect(fake.oscillators.map((o) => o.frequency.events[0].value)).toEqual(steps.map((s) => s.hz))
    const starts = fake.oscillators.map((o) => o.startedAt as number)
    expect(starts[1] - starts[0]).toBeCloseTo(0.6, 6)
    expect(starts[2] - starts[1]).toBeCloseTo(0.4, 6)
    expect(fake.oscillators.every((o) => o.type === 'sine')).toBe(true)
    expect(fake.oscillators.every((o) => o.connected.length === 1)).toBe(true)
  })
  it('the first tone starts a moment ahead, so its attack is not cut', async () => {
    tap()
    const p = playTone(440, 300)
    await vi.advanceTimersByTimeAsync(1000)
    await p
    expect(fake.oscillators[0].startedAt).toBeGreaterThan(fake.currentTime)
  })
})

describe('the volume ceiling holds', () => {
  it('no gain event anywhere is above MAX_GAIN, and every tone fades in and out from zero', async () => {
    tap()
    const p = playSequence([{ hz: 880, ms: 400 }, { hz: 1760, ms: 3000 }])
    await vi.advanceTimersByTimeAsync(8000)
    await p
    expect(PEAK_GAIN).toBeLessThanOrEqual(MAX_GAIN)
    expect(MAX_GAIN).toBeLessThanOrEqual(0.25)
    const all = fake.gains.flatMap((g) => g.gain.events)
    expect(all.length).toBeGreaterThan(0)
    for (const e of all) expect(e.value, JSON.stringify(e)).toBeLessThanOrEqual(MAX_GAIN)
    for (const g of fake.gains.slice(1)) {
      const ev = g.gain.events
      expect(ev[0]).toMatchObject({ kind: 'set', value: 0 })
      expect(ev[ev.length - 1]).toMatchObject({ kind: 'ramp', value: 0 })
      // The attack is a ramp up, never a jump.
      expect(ev[1].kind).toBe('ramp')
    }
  })
  it('the master gain is the ceiling', () => {
    tap(); void playTone(440, 300)
    expect(fake.gains[0].gain.events[0].value).toBe(MAX_GAIN)
  })
})

describe('unsafe or odd input is refused, never played', () => {
  it('pitch and length outside the range, and too many steps', async () => {
    tap()
    expect(await playTone(MIN_HZ - 1, 400)).toEqual({ ok: false, reason: 'invalid' })
    expect(await playTone(MAX_HZ + 1, 400)).toEqual({ ok: false, reason: 'invalid' })
    expect(await playTone(440, MIN_TONE_MS - 1)).toEqual({ ok: false, reason: 'invalid' })
    expect(await playTone(440, MAX_TONE_MS + 1)).toEqual({ ok: false, reason: 'invalid' })
    expect(await playTone(NaN, 400)).toEqual({ ok: false, reason: 'invalid' })
    expect(await playSequence([])).toEqual({ ok: false, reason: 'invalid' })
    const many = Array.from({ length: MAX_SEQUENCE_STEPS + 1 }, () => ({ hz: 440, ms: 100 }))
    expect(await playSequence(many)).toEqual({ ok: false, reason: 'invalid' })
    expect(fake.oscillators).toHaveLength(0)
  })
  it('a browser with no Web Audio says so', async () => {
    __test.reset({ factory: () => null, clock: () => now })
    tap()
    expect(await playTone(440, 400)).toEqual({ ok: false, reason: 'unsupported' })
  })
  it('toneSupported follows the browser', () => {
    __test.reset()
    const g = globalThis as { AudioContext?: unknown }
    const saved = g.AudioContext
    g.AudioContext = undefined
    expect(toneSupported()).toBe(false)
    g.AudioContext = FakeContext
    expect(toneSupported()).toBe(true)
    g.AudioContext = saved
  })
})

describe('iOS and Safari: a suspended context is resumed from the tap', () => {
  it('resume() is called and the tones then play', async () => {
    install('suspended')
    tap()
    const p = playTone(440, 300)
    await vi.advanceTimersByTimeAsync(1000)
    expect((await p).ok).toBe(true)
    expect(fake.resumed).toBe(1)
    expect(fake.oscillators).toHaveLength(1)
  })
  it('a context the browser will not start is reported, with nothing scheduled', async () => {
    install('suspended')
    fake.resume = () => Promise.resolve()
    tap()
    const p = playTone(440, 300)
    await vi.advanceTimersByTimeAsync(2000)
    expect(await p).toEqual({ ok: false, reason: 'suspended' })
    expect(fake.oscillators).toHaveLength(0)
  })
})

describe('stopping', () => {
  it('stopAllTones fades every tone out, settles the waiting play and silences later timers', async () => {
    tap()
    const p = playSequence([{ hz: 440, ms: 1000 }, { hz: 660, ms: 1000 }])
    await vi.advanceTimersByTimeAsync(10)
    stopAllTones()
    expect(await p).toEqual({ ok: true, status: 'stopped' })
    for (const g of fake.gains.slice(1)) expect(g.gain.events.some((e) => e.kind === 'target' && e.value === 0)).toBe(true)
    expect(fake.oscillators.every((o) => (o.stoppedAt as number) <= fake.currentTime + 0.1)).toBe(true)
  })
  it('a new play replaces the old one', async () => {
    tap()
    const first = playTone(440, 2000)
    await vi.advanceTimersByTimeAsync(10)
    const second = playTone(660, 300)
    await vi.advanceTimersByTimeAsync(2000)
    expect(await first).toEqual({ ok: true, status: 'stopped' })
    expect((await second).ok).toBe(true)
  })
})

describe("Bede's voice", () => {
  it('is stopped before a tone, and a tone never starts over it', async () => {
    tap()
    const calls: string[] = []
    let speaking = true
    setVoiceGuard({ stop: () => { calls.push('stop') }, isSpeaking: () => speaking })
    const blocked = playTone(440, 300)
    await vi.advanceTimersByTimeAsync(50)
    expect(await blocked).toEqual({ ok: false, reason: 'suspended' })
    expect(fake.oscillators).toHaveLength(0)
    speaking = false
    tap()
    const ok = playTone(440, 300)
    await vi.advanceTimersByTimeAsync(1000)
    expect((await ok).ok).toBe(true)
    expect(calls[0]).toBe('stop')
  })
})

describe('what the engine never does', () => {
  const SRC = readFileSync(resolve(__dirname, 'toneEngine.ts'), 'utf8')
  it('never reaches the microphone, the network or storage', () => {
    for (const banned of [/getUserMedia/, /MediaRecorder/, /createMediaStream/, /fetch\s*\(/, /XMLHttpRequest/, /localStorage/, /sessionStorage/, /new\s+Audio\s*\(/, /AudioBuffer/]) {
      expect(banned.test(SRC), String(banned)).toBe(false)
    }
  })
  it('only ever imports the audio-session helper', () => {
    expect([...SRC.matchAll(/^import .* from '(.*)'/gm)].map((m) => m[1])).toEqual(['./audioSession'])
  })
})

describe('the voice stop path also stops tones', () => {
  it("both apps' voice hooks call stopAllTones in stop()", () => {
    for (const p of [resolve(__dirname, '../hooks/useTextToSpeech.ts'), resolve(__dirname, '../../../demo/src/useTextToSpeech.ts')]) {
      const hook = readFileSync(p, 'utf8')
      expect(hook, p).toMatch(/stopAllTones/)
      expect(hook, p).toMatch(/const stop = useCallback\(\(\) => \{[\s\S]*?stopAllTones\(\)/)
    }
  })
})

// Keeps the directory helpers referenced for the shared-scan tests elsewhere.
void [readdirSync, statSync, join]
