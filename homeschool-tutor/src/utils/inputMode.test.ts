import { describe, expect, it } from 'vitest'

import { INPUT_MODES, turnInputMode } from './inputMode'

describe('turnInputMode', () => {
  it('is drawn when a picture is attached, whatever else', () => {
    expect(turnInputMode({ picture: true, voice: true, typed: false })).toBe('drawn')
    expect(turnInputMode({ picture: true, voice: false, typed: true })).toBe('drawn')
  })
  it('is spoken for words from the microphone', () => {
    expect(turnInputMode({ picture: false, voice: true, typed: false })).toBe('spoken')
  })
  it('is typed only when the child typed', () => {
    expect(turnInputMode({ picture: false, voice: false, typed: true })).toBe('typed')
  })
  it('is nothing otherwise: missing stays missing', () => {
    expect(turnInputMode({ picture: false, voice: false, typed: false })).toBeNull()
  })
  it('names the same three modes the server accepts', () => {
    expect([...INPUT_MODES]).toEqual(['typed', 'spoken', 'drawn'])
  })
})
