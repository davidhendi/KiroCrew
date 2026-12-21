/**
 * The ghost and its ring (`DesktopAgentGhost.tsx`): the pose for each mood
 * (pose-1 while a reply is read aloud, pose-8 while a card waits), a new pose
 * dissolving in over the one it replaces so the orb always shows a ghost, a ring
 * hidden from a screen reader with a still form under reduced motion, and
 * the one control for kept words, whose Not sent is a status for a screen
 * reader only and whose line runs out, or steps under reduced motion.
 */
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import { GHOST_POSE_URLS } from '../../components/GhostPoses'
import { i18nT } from '../../i18n/t'
import { OrbRing, SurfaceGhost, TakeHeard, hearingWidth } from './DesktopAgentGhost'

const motion = vi.hoisted(() => ({ reduced: false }))
vi.mock('../../hooks/useReducedMotion', () => ({ useReducedMotion: () => motion.reduced }))

describe('SurfaceGhost', () => {
  it.each([
    ['speaking', 0, 'pose-1'],
    ['waiting', 7, 'pose-8'],
    ['idle', 1, 'pose-2'],
    ['working', 4, 'pose-5'],
  ] as const)('shows %s as GHOST_POSE_URLS[%i], %s', (mood, index) => {
    render(<SurfaceGhost mood={mood} still />)
    const art = screen.getByTestId('desktop-agent-ghost')
    // GHOST_POSE_URLS lists pose-1 to pose-8 in order.
    expect(art).toHaveAttribute('src', GHOST_POSE_URLS[index])
    expect(art).toHaveAttribute('aria-hidden', 'true')
  })

  it('sits in the orb\'s 36 pt spot at the top left, and lets every press through', () => {
    render(<SurfaceGhost mood="idle" still={false} />)
    const spot = screen.getByTestId('desktop-agent-ghost-spot')
    expect(spot).toHaveClass('top-0', 'left-0', 'size-9', 'pointer-events-none')
    expect(spot).toHaveAttribute('aria-hidden', 'true')
  })

  it('bobs at work, and holds still under reduced motion', () => {
    const view = render(<SurfaceGhost mood="working" still={false} bob />)
    expect(screen.getByTestId('desktop-agent-ghost-bob')).toBeInTheDocument()
    view.rerender(<SurfaceGhost mood="working" still bob />)
    expect(screen.queryByTestId('desktop-agent-ghost-bob')).toBeNull()
  })

  it('a new pose dissolves in over the one it replaces, which stays until it has faded out', async () => {
    const view = render(<SurfaceGhost mood="working" still={false} bob />)
    const before = screen.getByTestId('desktop-agent-ghost')
    view.rerender(<SurfaceGhost mood="done" still={false} />)
    const poses = screen.getByTestId('desktop-agent-ghost-poses')
    // Both in the orb: the pose before, on its way out and named nothing, and the new one.
    expect(poses.querySelectorAll('img')).toHaveLength(2)
    expect(poses).toContainElement(before)
    expect(before).not.toHaveAttribute('data-testid')
    expect(screen.getByTestId('desktop-agent-ghost')).toHaveAttribute('data-mood', 'done')
    // They add up in a group of their own, so the two always make one ghost.
    expect(poses).toHaveClass('isolate')
    for (const pose of poses.querySelectorAll('img')) expect(pose).toHaveClass('mix-blend-plus-lighter')
    await waitFor(() => expect(poses.querySelectorAll('img')).toHaveLength(1))
    expect(poses).not.toContainElement(before)
  })

  it('the art is never drawn anew when the work starts or ends', () => {
    const view = render(<SurfaceGhost mood="working" still={false} />)
    const art = screen.getByTestId('desktop-agent-ghost')
    view.rerender(<SurfaceGhost mood="working" still={false} bob />)
    expect(screen.getByTestId('desktop-agent-ghost')).toBe(art)
    view.rerender(<SurfaceGhost mood="working" still={false} />)
    expect(screen.getByTestId('desktop-agent-ghost')).toBe(art)
    expect(screen.getByTestId('desktop-agent-ghost-poses').querySelectorAll('img')).toHaveLength(1)
  })

  it('under reduced motion a new pose takes the old one\'s place in the same frame', () => {
    const view = render(<SurfaceGhost mood="working" still />)
    view.rerender(<SurfaceGhost mood="done" still />)
    expect(screen.getByTestId('desktop-agent-ghost')).toHaveAttribute('data-mood', 'done')
    expect(screen.getByTestId('desktop-agent-ghost-poses').querySelectorAll('img')).toHaveLength(1)
  })
})

describe('OrbRing', () => {
  it('is hidden from a screen reader, takes no press, and draws nothing for none', () => {
    const view = render(<OrbRing ring="working" still={false} />)
    const ring = screen.getByTestId('desktop-agent-ring')
    expect(ring).toHaveAttribute('aria-hidden', 'true')
    expect(ring).toHaveAttribute('data-ring', 'working')
    expect(ring).toHaveClass('pointer-events-none')
    // Lucide's circle, never a hand-drawn one; the done ring starts open.
    expect(ring).toHaveClass('lucide-circle')
    expect(ring).toHaveAttribute('stroke-dashoffset', '0')
    view.rerender(<OrbRing ring="done" still={false} />)
    expect(screen.getByTestId('desktop-agent-ring')).toHaveAttribute('stroke-dashoffset', '60.74')
    view.rerender(<OrbRing ring="none" still={false} />)
    expect(screen.queryByTestId('desktop-agent-ring')).toBeNull()
  })

  it('takes its still form under reduced motion', () => {
    render(<OrbRing ring="sending" still />)
    expect(screen.getByTestId('desktop-agent-ring')).toHaveAttribute('data-still', 'true')
  })

  it('hears the voice as a width from 2 to 4 pt', () => {
    expect(hearingWidth(0)).toBe(2)
    expect(hearingWidth(0.5)).toBe(3)
    expect(hearingWidth(4)).toBe(4)
    render(<OrbRing ring="hearing" level={0.5} still={false} />)
    expect(screen.getByTestId('desktop-agent-ring').style.getPropertyValue('--da-ring-w')).toBe('3px')
  })
})

describe('TakeHeard', () => {
  beforeEach(() => { motion.reduced = false })

  it('says the words were not sent, for a screen reader only, and its line starts again with each hold', () => {
    const view = render(<TakeHeard words="did you see the game" round={1} onTake={() => {}} />)
    const held = screen.getByTestId('desktop-agent-take-heard-held')
    expect(held).toHaveTextContent(i18nT('desktopAgent.panel.not_sent'))
    expect(held).toHaveClass('sr-only')
    expect(held).toHaveAttribute('role', 'status')
    expect(screen.getByTestId('desktop-agent-take-heard')).toHaveAccessibleName('Send “did you see the game”')
    const first = screen.getByTestId('desktop-agent-take-heard-expiry')
    view.rerender(<TakeHeard words="did you see the game" round={1} onTake={() => {}} />)
    expect(screen.getByTestId('desktop-agent-take-heard-expiry')).toBe(first)
    view.rerender(<TakeHeard words="did you see the game" round={2} onTake={() => {}} />)
    expect(screen.getByTestId('desktop-agent-take-heard-expiry')).not.toBe(first)
  })

  it('keeps the line under reduced motion, in its stepped form, and keeps Not sent', () => {
    motion.reduced = true
    render(<TakeHeard words="did you see the game" round={1} onTake={() => {}} />)
    expect(screen.getByTestId('desktop-agent-take-heard-expiry')).toHaveAttribute('data-still', 'true')
    expect(screen.getByTestId('desktop-agent-take-heard-held')).toBeInTheDocument()
  })
})
