/**
 * The shared Watch, Together, Your turn frame. Its way back to Bede is a
 * child's tap target, so it meets the K-2 baseline's 56 px at normal text
 * (3.5rem) and grows with the text-size control, except on a very narrow header
 * (200% text on a phone) where it stays 56 px so it does not eat the title's width.
 */
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import i18n from '../../i18n'
import RoutineShell from './RoutineShell'

afterEach(cleanup)

describe('RoutineShell', () => {
  it('marks the current step and closes from a 56 px button', async () => {
    await i18n.changeLanguage('en')
    const onClose = vi.fn()
    render(<RoutineShell title="Practice" step="together" onClose={onClose}><p>inside</p></RoutineShell>)
    expect(screen.getByText('Together').getAttribute('aria-current')).toBe('step')
    expect(screen.getByRole('list').className).toContain('flex-wrap')
    const back = screen.getByRole('button', { name: 'Back to Bede' })
    expect(back.className).toContain('min-h-14')
    expect(back.className).toContain('min-w-14')
    expect(back.className).toContain('[@container(max-width:16rem)]:min-h-[56px]')
    expect(back.className).toContain('[@container(max-width:16rem)]:min-w-[56px]')
    expect(back.className).not.toMatch(/\[44px\]/)
    fireEvent.click(back)
    expect(onClose).toHaveBeenCalledOnce()
  })
  it('keeps a long title readable at 200% text on a 375 px phone', async () => {
    // jsdom evaluates no layout or container queries; the rendering was
    // measured in real Chromium (375x667 and 820x1180, 87.5/100/200% text).
    // These pin the classes that produce it.
    await i18n.changeLanguage('en')
    render(<RoutineShell title="Reasoning Practice" step="watch" onClose={() => {}}><p>x</p></RoutineShell>)
    const heading = screen.getByRole('heading', { name: 'Reasoning Practice' })
    // Wraps, never clips; break-words is only the last resort for one long word.
    expect(heading.className).toContain('break-words')
    expect(heading.className).not.toContain('truncate')
    // On a narrow header the title takes a whole row, so the close button and
    // steps do not squeeze it into a sliver.
    expect(heading.className).toContain('basis-full')
    // Clearance for the fixed 44 px text-size button, as the lesson header has it.
    const header = heading.closest('header')!
    expect(header.className).toContain('pr-[max(3.75rem,calc(1rem_+_44px))]')
    expect(header.className).not.toContain('pr-16')
    // Container queries on the header's own width in rem, not viewport breakpoints.
    expect(header.className).toContain('[container-type:inline-size]')
    expect(header.className).not.toMatch(/\bsm:(order|w)-/)
    // On a very narrow header only the current step is shown, so the steps do not stack into a tall block.
    const steps = screen.getAllByRole('listitem')
    expect(steps[0].className).not.toContain('sr-only')
    expect(steps[1].className).toContain('[@container(max-width:16rem)]:sr-only')
  })
})
