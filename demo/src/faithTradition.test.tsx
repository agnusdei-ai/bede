/**
 * The church-tradition dropdown (owner direction 2026-11-29) is one control
 * in both apps: the demo's copy is the app's file apart from its import, and
 * a value saved before the dropdown existed is kept rather than dropped.
 */
import { readFileSync } from 'node:fs'
import { join, resolve } from 'node:path'
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

import './i18n'
import en from './i18n/locales/en.json'
import es from './i18n/locales/es.json'
import FaithTraditionSelect from './FaithTraditionSelect'
import { FAITH_TRADITIONS } from './api'

const app = resolve(__dirname, '../../homeschool-tutor/src')
const read = (p: string) => readFileSync(p, 'utf8')
afterEach(cleanup)

describe('the church-tradition dropdown', () => {
  it('is the app component apart from its import', () => {
    const norm = (s: string) => s.replace(/^import \{ FAITH_TRADITIONS \} from .*$/m, '').replace(/^ \* Mirror.*$/m, '')
    expect(norm(read(join(__dirname, 'FaithTraditionSelect.tsx'))))
      .toBe(norm(read(join(app, 'components/FaithTraditionSelect.tsx'))))
  })

  it('offers the same list as the app, with a label in both languages', () => {
    expect(read(join(app, 'types/index.ts'))).toContain(
      "'Catholic', 'Orthodox', 'Protestant', 'Non-denominational Christian',")
    for (const v of FAITH_TRADITIONS) {
      expect((en.faithTraditionOptions as Record<string, string>)[v]).toBeTruthy()
      expect((es.faithTraditionOptions as Record<string, string>)[v]).toBeTruthy()
    }
  })

  it('starts on "Prefer not to say" and stores the chosen value', () => {
    const onChange = vi.fn()
    render(<FaithTraditionSelect id="t" value="" onChange={onChange} />)
    const select = screen.getByRole('combobox') as HTMLSelectElement
    expect(select.value).toBe('')
    expect(screen.getByRole('option', { name: en.faithTraditionOptions.none })).toBeTruthy()
    expect(screen.getAllByRole('option')).toHaveLength(FAITH_TRADITIONS.length + 1)
    fireEvent.change(select, { target: { value: 'Orthodox' } })
    expect(onChange).toHaveBeenCalledWith('Orthodox')
  })

  it('keeps a value saved before the dropdown as its own choice', () => {
    render(<FaithTraditionSelect id="t" value="Baptist" onChange={() => {}} />)
    expect((screen.getByRole('combobox') as HTMLSelectElement).value).toBe('Baptist')
  })

  it('is what the start screen and the parent panel use, with no folded "Tell Bede more" section', () => {
    const appSrc = read(join(__dirname, 'App.tsx'))
    expect(appSrc).toContain('<FaithTraditionSelect')
    expect(appSrc).not.toContain('moreAboutLearner')
    expect(read(join(__dirname, 'DemoParentSetup.tsx'))).toContain('<FaithTraditionSelect')
    expect(read(join(app, 'pages/ParentSetup.tsx'))).toContain('<FaithTraditionSelect')
  })
})
