// The debug overlay (hooks/debugBus.ts) is screenshot-able and gets pasted
// into bug reports, so no line in it may carry what Bede said or what the
// child said. Lines report a length (chars=N) instead. This reads every
// logDebug call in both apps rather than one hook, since a transcript can be
// logged from any component that holds it.
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const ROOTS = [resolve(__dirname), resolve(__dirname, '../../demo/src')]

function sourceFiles(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return name === 'node_modules' ? [] : sourceFiles(path)
    return /\.(ts|tsx)$/.test(name) && !/\.test\.(ts|tsx)$/.test(name) ? [path] : []
  })
}

// Anything spoken or typed: Bede's line, a piece of it, or the child's words.
const SPEECH_VALUE = /\$\{[^}]*\b(text|clean|cleanText|transcript|trimmed|pendingVoiceTranscript|interim|piece\.text|ttsPreview)\b(?!\??\.length)[^}]*\}/

function logDebugCalls(source: string): string[] {
  const calls: string[] = []
  const re = /logDebug\(/g
  let m: RegExpExecArray | null
  while ((m = re.exec(source))) {
    let depth = 1
    let i = m.index + m[0].length
    while (i < source.length && depth > 0) {
      if (source[i] === '(') depth += 1
      else if (source[i] === ')') depth -= 1
      i += 1
    }
    calls.push(source.slice(m.index, i))
  }
  return calls
}

describe('debug log lines carry no speech text', () => {
  it('no logDebug call in either app interpolates what was said', () => {
    const offenders = ROOTS.flatMap((root) => sourceFiles(root).flatMap((path) =>
      logDebugCalls(readFileSync(path, 'utf8'))
        .filter((call) => SPEECH_VALUE.test(call))
        .map((call) => `${relative(resolve(__dirname, '../..'), path)}: ${call.slice(0, 120)}`)))
    expect(offenders).toEqual([])
  })

  it('the check catches a line that logs the words', () => {
    const planted = 'logDebug(`TTS speak() text="${clean.slice(0, 42)}"`)'
    expect(logDebugCalls(planted).some((c) => SPEECH_VALUE.test(c))).toBe(true)
    expect(logDebugCalls('logDebug(`x chars=${clean.length}`)').some((c) => SPEECH_VALUE.test(c))).toBe(false)
    expect(logDebugCalls('logDebug(`x chars=${transcript?.length ?? 0}`)').some((c) => SPEECH_VALUE.test(c))).toBe(false)
  })
})
