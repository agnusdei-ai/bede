/**
 * While Bede streams a reply, every chunk updates the store. Only the
 * streaming placeholder's message object changes (appendAssistantChunk keeps
 * every other message identical), so MessageBubble is memoized and given
 * stable props: an older bubble must not re-render when a chunk arrives.
 * Renders are counted through renderEmphasis, which every text bubble calls
 * once per render.
 */
import { act, cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import i18n from '../i18n'
import { useSessionStore } from '../store/sessionStore'
import type { SessionConfig } from '../types'

const { renderSpy } = vi.hoisted(() => ({ renderSpy: vi.fn() }))
vi.mock('../utils/renderEmphasis', async (importOriginal) => {
  const real = await importOriginal<typeof import('../utils/renderEmphasis')>()
  return {
    ...real,
    renderEmphasis: (text: string) => {
      renderSpy(text)
      return real.renderEmphasis(text)
    },
  }
})

import SocraticChat from './SocraticChat'

const CONFIG = {
  student_name: 'Ada',
  grade: '4',
  grade_stage: '3-5',
  subjects: ['living_books'],
} as unknown as SessionConfig

beforeEach(() => {
  i18n.changeLanguage('en')
  sessionStorage.clear()
  // The opener's request never answers; this test drives the store itself.
  vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {})))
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
})

describe('MessageBubble renders during streaming', () => {
  it('does not re-render an unchanged bubble when a new chunk arrives', async () => {
    render(<SocraticChat />)
    act(() => {
      const st = useSessionStore.getState()
      // Clear the opener's placeholder, then lay down one finished exchange.
      st.finalizeAssistantMessage()
      st.addUserMessage('Sample earlier answer')
      st.appendAssistantChunk('Sample earlier reply')
      st.finalizeAssistantMessage()
      st.addUserMessage('Sample new answer')
    })
    expect(await screen.findByText('Sample earlier reply')).toBeTruthy()

    renderSpy.mockClear()
    act(() => { useSessionStore.getState().appendAssistantChunk('Sample ') })
    act(() => { useSessionStore.getState().appendAssistantChunk('streamed words') })
    expect(screen.getByText('Sample streamed words')).toBeTruthy()

    const rendered = renderSpy.mock.calls.map((c) => c[0] as string)
    // The streaming bubble re-rendered for each chunk...
    expect(rendered).toContain('Sample streamed words')
    // ...and none of the unchanged bubbles did.
    expect(rendered).not.toContain('Sample earlier answer')
    expect(rendered).not.toContain('Sample earlier reply')
    expect(rendered).not.toContain('Sample new answer')
  })

  it('jumps to the bottom while streaming and scrolls smoothly otherwise', async () => {
    const scroll = vi.fn()
    Element.prototype.scrollIntoView = scroll
    render(<SocraticChat />)
    act(() => {
      const st = useSessionStore.getState()
      st.finalizeAssistantMessage()
      st.addUserMessage('Sample answer')
    })
    scroll.mockClear()
    act(() => { useSessionStore.getState().appendAssistantChunk('Sample chunk') })
    expect(scroll).toHaveBeenCalled()
    expect(scroll.mock.calls.every(([opts]) => opts?.behavior === 'auto')).toBe(true)
    scroll.mockClear()
    act(() => { useSessionStore.getState().finalizeAssistantMessage() })
    expect(scroll).toHaveBeenLastCalledWith({ behavior: 'smooth' })
  })
})
