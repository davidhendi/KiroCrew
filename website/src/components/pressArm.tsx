/**
 * A card's arm: the controls that commit an answer take no press for a set
 * time after the card appears, moves or changes size, so a press aimed at
 * what was on screen before lands on nothing.
 *
 * - `usePressArm` watches the card's box (its place and size, and the
 *   window's place on the screen) on every render, on a resize of the card,
 *   its parent or the window, and on a change of the `awayAttr` attribute on
 *   any element. A change starts the time over. While an element around the
 *   card carries `awayAttr` (the card is held out of view), the time does not
 *   run; it starts again once the card is back in view.
 * - `ready()` is read at press time, so a press in the same frame as a change
 *   is refused too. `armed` is the same answer for drawing.
 * - `ArmFade` draws an armed control at 45 % opacity and fades it in over the
 *   arm's time; under reduced motion it holds at 45 % and then shows in full.
 *
 * A control under the arm keeps its focus and stays in the tab order: it is
 * `aria-disabled` while the time runs, never `disabled`.
 */
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from 'react'
import { motion, useAnimationControls } from 'framer-motion'
import { useReducedMotion } from '../hooks/useReducedMotion'

/** How a card arms. */
export interface PressArmOptions {
  /** How long, in ms, the controls take no press after a change. */
  ms: number
  /** An attribute an element around the card carries while the card is held
   *  out of view. */
  awayAttr?: string
}

export interface PressArm {
  /** For the card's root element. */
  ref: (el: HTMLElement | null) => void
  /** Whether a press may commit now. */
  ready: () => boolean
  /** The same, as of this render. */
  armed: boolean
  /** Counts the starts of the time, so a fade can start over with it. */
  round: number
  ms: number
}

/** The opacity of a control whose time still runs. */
export const ARMING_OPACITY = 0.45

/** Where the card is and how big, with the window's place on the screen. */
function boxOf(el: HTMLElement): string {
  const r = el.getBoundingClientRect()
  return `${r.left},${r.top},${r.width},${r.height},${window.screenX},${window.screenY}`
}

export function usePressArm({ ms, awayAttr }: PressArmOptions): PressArm {
  const node = useRef<HTMLElement | null>(null)
  const [el, setEl] = useState<HTMLElement | null>(null)
  const readyNow = useRef(false)
  const [armed, setArmed] = useState(false)
  const [round, setRound] = useState(0)
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined)
  const box = useRef<string | null>(null)
  const away = useRef(false)

  const check = useCallback(() => {
    const at = node.current
    if (!at) return
    const nowAway = Boolean(awayAttr && at.closest(`[${awayAttr}]`))
    const now = boxOf(at)
    if (now === box.current && nowAway === away.current) return
    box.current = now
    away.current = nowAway
    clearTimeout(timer.current)
    readyNow.current = false
    setArmed(false)
    setRound(n => n + 1)
    if (nowAway) return
    timer.current = setTimeout(() => {
      readyNow.current = true
      setArmed(true)
    }, ms)
  }, [awayAttr, ms])

  // A render can move the card or change its size.
  useLayoutEffect(() => { check() })

  useEffect(() => {
    if (!el) return
    const resized = typeof ResizeObserver === 'function' ? new ResizeObserver(() => check()) : null
    resized?.observe(el)
    if (el.parentElement) resized?.observe(el.parentElement)
    const held = awayAttr && typeof MutationObserver === 'function' ? new MutationObserver(() => check()) : null
    if (held && awayAttr) held.observe(document.documentElement, { attributes: true, attributeFilter: [awayAttr], subtree: true })
    window.addEventListener('resize', check)
    return () => {
      resized?.disconnect()
      held?.disconnect()
      window.removeEventListener('resize', check)
    }
  }, [el, awayAttr, check])

  useEffect(() => () => clearTimeout(timer.current), [])

  const ref = useCallback((at: HTMLElement | null) => {
    node.current = at
    // A card that comes back counts as one that appears.
    if (!at) box.current = null
    setEl(at)
  }, [])
  // A window move (a display unplugged) fires none of the checks above, so a
  // press looks again: a card that moved starts its time over.
  const ready = useCallback(() => {
    check()
    return readyNow.current
  }, [check])
  return { ref, ready, armed, round, ms }
}

/** Fades the controls under *arm* in over its time. Decorative: the
 *  controls' own `aria-disabled` says they take no press yet. */
export function ArmFade({ arm, className = '', children }: { arm: PressArm; className?: string; children: ReactNode }) {
  const still = useReducedMotion()
  const controls = useAnimationControls()
  const { armed, round, ms } = arm
  useEffect(() => {
    if (armed) {
      controls.set({ opacity: 1 })
      return
    }
    controls.set({ opacity: ARMING_OPACITY })
    if (!still) void controls.start({ opacity: 1, transition: { duration: ms / 1000, ease: 'linear' } })
  }, [armed, round, ms, still, controls])
  return (
    <motion.span
      className={`inline-flex shrink-0 ${className}`}
      initial={{ opacity: armed ? 1 : ARMING_OPACITY }}
      animate={controls}
      data-armed={armed ? 'true' : 'false'}
    >
      {children}
    </motion.span>
  )
}
