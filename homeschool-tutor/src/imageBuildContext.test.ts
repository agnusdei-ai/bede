/**
 * The UI image builds from homeschool-tutor/ alone and its `npm run build`
 * type-checks every file under src/, tests included. A static import of a
 * file outside homeschool-tutor/ (the backend's data, the demo) resolves on a
 * developer's machine and in the unit-test job, and fails only inside the
 * image, which is what kept full-stack-boot red from #1000 until the fix that
 * added this guard. A test that needs such a file reads it at run time with
 * readFileSync, as the rest of this suite does.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { dirname, join, relative, resolve } from 'node:path'
import { describe, expect, it } from 'vitest'

const APP = resolve(import.meta.dirname, '..')
const SRC = join(APP, 'src')
const IMPORT = /(?:^|\n)\s*(?:import|export)\b[^;'"]*?from\s*['"]([^'"]+)['"]|\bimport\(\s*['"]([^'"]+)['"]\s*\)/g

function files(dir: string): string[] {
  return readdirSync(dir).flatMap((name) => {
    const path = join(dir, name)
    if (statSync(path).isDirectory()) return files(path)
    return /\.(ts|tsx)$/.test(name) ? [path] : []
  })
}

export function importsOutsideApp(path: string, source: string): string[] {
  const out: string[] = []
  for (const m of source.matchAll(IMPORT)) {
    const spec = m[1] ?? m[2]
    if (!spec.startsWith('.')) continue
    const target = relative(APP, resolve(dirname(path), spec))
    if (target.startsWith('..')) out.push(spec)
  }
  return out
}

describe('the UI image builds from homeschool-tutor/ alone', () => {
  it('no source or test file statically imports a file outside it', () => {
    const offenders = files(SRC).flatMap((path) =>
      importsOutsideApp(path, readFileSync(path, 'utf8')).map((spec) => `${relative(APP, path)}: ${spec}`))
    expect(offenders).toEqual([])
  })

  it('catches the import that broke the image build', () => {
    const path = join(SRC, 'components', 'X.test.tsx')
    expect(importsOutsideApp(path,
      "import grade9 from '../../../homeschool-api/data/curriculum/upper-student/g9-science.json'\n"))
      .toEqual(['../../../homeschool-api/data/curriculum/upper-student/g9-science.json'])
    expect(importsOutsideApp(path, "import x from '../utils/y'\nimport z from 'react'\n")).toEqual([])
  })
})
