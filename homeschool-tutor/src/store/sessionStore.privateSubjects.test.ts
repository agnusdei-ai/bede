import { beforeEach, describe, expect, it } from 'vitest'
import { getApiMessages, getSummaryMessages, useSessionStore } from './sessionStore'
import { segmentMessages } from '../utils/lessonSaving'
import type { Subject } from '../types'

const say = (subject: Subject, text: string) => {
  useSessionStore.setState({ currentSubject: subject })
  const store = useSessionStore.getState()
  store.addUserMessage(text)
  store.appendAssistantChunk(`heard ${text}`)
  store.finalizeAssistantMessage()
}

describe('faith subject conversations are not kept', () => {
  beforeEach(() => useSessionStore.setState({ displayMessages: [] }))

  it('leaves them out of what is saved or summarised, and keeps them for the lesson', () => {
    say('mathematics', 'seven')
    say('morning_time', 'my grandma')
    say('scripture', 'Joseph')
    say('saints', 'Francis')
    const all = useSessionStore.getState().displayMessages
    expect(segmentMessages(all, 0).map((m) => m.content)).toEqual(['seven', 'heard seven'])
    expect(all.filter((m) => !m.private)).toHaveLength(2)
    expect(getApiMessages(all)).toHaveLength(8)
  })

  it('keeps a reply private when the lesson moves on while it is still arriving', () => {
    useSessionStore.setState({ currentSubject: 'morning_time' })
    useSessionStore.getState().addUserMessage('my grandma')
    useSessionStore.getState().appendAssistantChunk('We will remember her.')
    useSessionStore.setState({ currentSubject: 'mathematics' })
    useSessionStore.getState().finalizeAssistantMessage()
    expect(segmentMessages(useSessionStore.getState().displayMessages, 0)).toEqual([])
  })
})

describe('a summary leaves out a message Bede never answered', () => {
  beforeEach(() => useSessionStore.setState({ displayMessages: [], currentSubject: 'mathematics' }))
  const sent = () => getSummaryMessages(useSessionStore.getState().displayMessages).map((m) => m.content)

  it('when an error card took the place of the reply', () => {
    say('mathematics', 'seven')
    useSessionStore.getState().addUserMessage('lost')
    useSessionStore.getState().addToolMessage('error', 'No connection')
    say('mathematics', 'eight')
    expect(sent()).toEqual(['seven', 'heard seven', 'No connection', 'eight', 'heard eight'])
  })

  it('when the session ends before the reply, and in a faith subject', () => {
    say('saints', 'Francis')
    say('mathematics', 'seven')
    useSessionStore.getState().addUserMessage('still waiting')
    expect(sent()).toEqual(['seven', 'heard seven'])
  })
})
