/**
 * Keeps the keys in the desktop agent's panel when the control that has them
 * leaves the screen or turns off: gone with its own press or with the change
 * that press makes (Resume in a Pause's place, a Send whose words went, an
 * answered card), with a change in the run (kept words that take a run row's
 * slot), or with the face it was on. A control says where its keys go
 * (`carryAs`):
 *
 * - `slot`: a run row's one control beside Stop and the orb (`runSlot`): the
 *   control in a run row's slot now, else the face's orb.
 * - `take`: Send what you said, in a run row's slot or on the listening face:
 *   as `slot`. It never takes a slot's keys, since its press sends.
 * - `switch`: the input switch, the mode button or Stop listening in its
 *   place: the switch now on the face, else the orb.
 * - `send`: the field's Send: the field, else the orb.
 * - The field: the face's orb.
 * - Any other control: in a card that stays, the card's answer that commits
 *   nothing (`CARD_FOCUS`); else the face's orb, else the field.
 *
 * They never go to Stop, Allow, Submit or Send what you said, and a card
 * that comes takes none, so a stray Enter commits nothing. Only a control
 * that left while it had the keys moves them: a blur that leaves its control
 * on screen and on (a press on the face's background, a program's blur)
 * moves nothing. A control that turns off loses its keys as one that left
 * does: the browser takes them off it. With nowhere to go yet (a card's
 * face, which has no orb and no field), they wait for the next face. The
 * ring shows only after a key (`carryFocus`). The page's own commits settle
 * a loss before a paint; any other commit (a card's page, a grant read)
 * settles it when the document's nodes change or a control turns off.
 */
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, type FocusEvent, type RefObject } from 'react'
import { CARD_FOCUS_SELECTOR } from '../../components/compactCard'
import { carryFocus } from '../../lib/quietFocusReturn'

/** Where a control's keys go when it leaves the screen. */
export type Carry = 'slot' | 'take' | 'switch' | 'send'

const CARRY_ATTR = 'data-carry'

/** The attribute that names where a control's keys go, to spread on it. */
export const carryAs = (kind: Carry) => ({ [CARRY_ATTR]: kind })

/** The control that has the keys, as it was when it took them. *card*: the
 *  answer that commits nothing in the card it is in, if any. */
interface Held { el: HTMLElement; carry: string | null; field: boolean; card: HTMLElement | null }

/** Whether *el* can no longer hold the keys: off the screen, or turned off. */
const lost = (el: HTMLElement) => !el.isConnected || el.matches(':disabled')

/** *el*, when it can take the keys: on the face on screen, not on the still
 *  copy the surface shows while a face changes (`inert`), and on. */
function usable(el: HTMLElement | null | undefined): HTMLElement | null {
  return el && !lost(el) && !el.closest('[inert]') ? el : null
}

/** The first control marked to take a *kind* carry that can take the keys. */
function onScreen(kind: Carry): HTMLElement | null {
  for (const el of document.querySelectorAll<HTMLElement>(`[${CARRY_ATTR}="${kind}"]`)) {
    if (usable(el)) return el
  }
  return null
}

export interface FocusCarry {
  /** The field's ref, for every face's field: it passes the element on to
   *  *fieldRef*. */
  carryField: (el: HTMLInputElement | null) => void
  /** The ref of each face's orb. */
  orb: RefObject<HTMLButtonElement>
  /** For the element around every face. */
  handlers: {
    onFocusCapture: (e: FocusEvent<HTMLElement>) => void
    onBlurCapture: (e: FocusEvent<HTMLElement>) => void
  }
}

export function useFocusCarry(fieldRef: (el: HTMLInputElement | null) => void): FocusCarry {
  const orb = useRef<HTMLButtonElement>(null)
  const field = useRef<HTMLInputElement | null>(null)
  const held = useRef<Held | null>(null)
  const carryField = useCallback((el: HTMLInputElement | null) => {
    field.current = el
    fieldRef(el)
  }, [fieldRef])

  const settle = useCallback(() => {
    const was = held.current
    if (!was || !lost(was.el)) return
    // The keys went somewhere else first: the person's, or a program's.
    const now = document.activeElement
    if (now && now !== document.body && now !== was.el) {
      held.current = null
      return
    }
    let to: HTMLElement | null
    if (was.field) to = usable(orb.current)
    else if (was.carry === 'slot' || was.carry === 'take') to = onScreen('slot') ?? usable(orb.current)
    else if (was.carry === 'switch') to = onScreen('switch') ?? usable(orb.current)
    else if (was.carry === 'send') to = usable(field.current) ?? usable(orb.current)
    else to = usable(was.card) ?? usable(orb.current) ?? usable(field.current)
    // Nowhere yet: the next commit places them.
    if (!to) return
    held.current = null
    carryFocus(to)
  }, [])

  useLayoutEffect(settle)
  useEffect(() => {
    const watch = new MutationObserver(settle)
    watch.observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['disabled'] })
    return () => watch.disconnect()
  }, [settle])

  const handlers = useMemo(() => ({
    onFocusCapture: (e: FocusEvent<HTMLElement>) => {
      const el = e.target
      const card = el.closest('[data-card]')?.querySelector<HTMLElement>(CARD_FOCUS_SELECTOR) ?? null
      held.current = { el, carry: el.getAttribute(CARRY_ATTR), field: el === field.current, card: card === el ? null : card }
    },
    onBlurCapture: (e: FocusEvent<HTMLElement>) => {
      if (e.relatedTarget) return
      const el = e.target
      // Read once the blur is over: a control still on screen and on without
      // the keys gave them up; one that keeps them lost only its window's
      // focus.
      queueMicrotask(() => {
        if (held.current?.el === el && !lost(el) && document.activeElement !== el) held.current = null
      })
    },
  }), [])

  return { carryField, orb, handlers }
}
