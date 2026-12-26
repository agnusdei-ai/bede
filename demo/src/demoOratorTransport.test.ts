import { afterEach, describe, expect, it, vi } from 'vitest'

const ok = (body: unknown) =>
  new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } })

describe("demo Orator's Studio transport", () => {
  afterEach(() => {
    vi.unstubAllEnvs()
    vi.unstubAllGlobals()
    vi.resetModules()
  })

  it('reads and compares through the demo-only routes and records nothing', async () => {
    vi.stubEnv('VITE_DEMO_API_BASE', 'https://api.example.test/')
    vi.resetModules()
    const fetchMock = vi.fn().mockImplementation(async () => ok({ lines: [], heard_nothing: true }))
    vi.stubGlobal('fetch', fetchMock)
    const { demoOratorTransport, fetchDemoOratorStatus } = await import('./api')
    const transport = demoOratorTransport('session-token')

    await fetchDemoOratorStatus('session-token')
    await transport.passages()
    await transport.passage('scene.witches')
    await transport.compare('scene.witches', 0, 'When shall we three meet again')
    expect(await transport.finish('scene.witches', 'r-1')).toEqual({ recorded: false })

    const urls = fetchMock.mock.calls.map(([u]) => String(u))
    expect(urls).toEqual([
      'https://api.example.test/orators-studio/demo/status',
      'https://api.example.test/orators-studio/demo/passages',
      'https://api.example.test/orators-studio/demo/passages/scene.witches',
      'https://api.example.test/orators-studio/demo/compare',
    ])
    const compare = fetchMock.mock.calls[3][1] as RequestInit
    expect(compare.method).toBe('POST')
    expect(JSON.parse(String(compare.body))).toEqual({ passage_id: 'scene.witches', turn: 0, text: 'When shall we three meet again' })
    expect((compare.headers as Record<string, string>).Authorization).toBe(['Bearer', 'session-token'].join(' '))
  })
})
