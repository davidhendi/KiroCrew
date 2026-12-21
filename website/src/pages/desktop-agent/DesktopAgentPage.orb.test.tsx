/**
 * The orb on the desktop agent panel's page: the frame pinned at the window's
 * top left on a shell that keeps that corner, so every face grows right and
 * down from the orb, and centered on an older shell, whose window grows both
 * ways from its top center; the empty typing
 * face folding to the orb when its field loses the keys, with no timer, and a
 * press on the orb opening typing, never the microphone; the keys staying in
 * the panel when the field leaves while it has them (the next face's orb
 * takes them, with its ring only after a key, and the surface's edge rings
 * only for the field's focus), and when the switch does (Stop listening in
 * its place takes them, and the switch again after it); a session's two
 * Escapes with no field on the face; the reading-aloud face's orb, Steps,
 * which opens the run; the working face's reveal, heard on the frame, which
 * adds Pause and never moves the keys; and the opened run's one announcer
 * for each new step. The faces' own rulings
 * are `orbRuling.test.ts`'s, `DesktopAgentOrb.test.tsx`'s and
 * `useOrbReveal.test.ts`'s.
 */
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import { bridge, endDesktopAgentPageCase, enter, escape, field, fx, mount, openIsland, panel, press, ready, resetDesktopAgentPageCase, shortcut, SLOT, state, tool, type, viewIs } from '../../test/desktopAgentPageSetup'
import { api } from '../../api/client'
import { i18nT } from '../../i18n/t'
import { INPUT_MODE_STORAGE_KEY } from './useDesktopAgentPanel'
import { appendSlotMessage, setVoicePlaying } from '../../store/chatSlice'
import { DESKTOP_AGENT_STATE_QUERY_KEY } from '../../api/desktopAgentStateQuery'

beforeEach(() => {
  resetDesktopAgentPageCase()
  localStorage.setItem(INPUT_MODE_STORAGE_KEY, 'typing')
})

afterEach(() => {
  fx.sendTurn.mockReset()
  endDesktopAgentPageCase()
})

/** The field loses the keys to another app: its blur to nothing in the page. */
const keysLeave = () => fireEvent.blur(field(), { relatedTarget: null })

describe('desktop agent panel: the orb', () => {
  it('pins the frame at the window\'s top left, so the orb never moves', async () => {
    mount(state('idle'))
    await ready()
    const frame = screen.getByTestId('desktop-agent-frame')
    expect(frame).toHaveClass('absolute', 'top-0', 'left-0')
    expect(frame).not.toHaveClass('left-1/2')
    expect(frame.className).not.toContain('translate')
    // A summons' way in moves the ghost's spot, the orb's 36 pt at the
    // surface's top left, by position; no box the window's fit reads is
    // scaled, so the window is never told a size the face is not.
    const spot = screen.getByTestId('desktop-agent-ghost-spot')
    expect(screen.getByTestId('desktop-agent-surface')).toContainElement(spot)
    expect(spot).toHaveClass('absolute', 'top-0', 'left-0', 'size-9')
    expect(screen.queryByTestId('desktop-agent-summon')).toBeNull()
  })

  it('on an older shell, which does not say it keeps the top-left corner, keeps the centered frame its window grows around', async () => {
    delete (bridge as { pinsPanelOrigin?: boolean }).pinsPanelOrigin
    mount(state('idle'))
    await ready()
    const frame = screen.getByTestId('desktop-agent-frame')
    expect(frame).toHaveClass('absolute', 'top-0', 'left-1/2', '-translate-x-1/2')
    expect(frame).not.toHaveClass('left-0')
  })

  it('takes only a literal true as the promise: anything else keeps the centered frame', async () => {
    (bridge as { pinsPanelOrigin?: unknown }).pinsPanelOrigin = 'true'
    mount(state('idle'))
    await ready()
    expect(screen.getByTestId('desktop-agent-frame')).toHaveClass('left-1/2', '-translate-x-1/2')
  })

  it('the empty typing face folds to the orb when its field loses the keys, with no timer, and stays', async () => {
    mount(state('idle'))
    await ready()
    expect(panel()).toHaveAttribute('data-view', 'pill')
    act(() => { keysLeave() })
    await viewIs('orb')
    expect(screen.queryByTestId('desktop-agent-field')).toBeNull()
    const orb = screen.getByTestId('desktop-agent-orb')
    expect(orb).toHaveAccessibleName(i18nT('desktopAgent.ask'))
    expect(screen.getByTestId('desktop-agent-ghost')).toHaveAttribute('data-mood', 'idle')
    expect(screen.queryByTestId('desktop-agent-ring')).toBeNull()
    expect(bridge.hidePanel).not.toHaveBeenCalled()
  })

  it('a typing face with words, or a press inside the panel, does not fold', async () => {
    mount(state('idle'))
    await ready()
    type('open Notes')
    act(() => { keysLeave() })
    expect(panel()).toHaveAttribute('data-view', 'pill')
    type('')
    // The keys go to a control on the face: still the panel's.
    act(() => { fireEvent.blur(field(), { relatedTarget: screen.getByTestId('desktop-agent-mode') }) })
    expect(panel()).toHaveAttribute('data-view', 'pill')
  })

  it('a listening face never folds', async () => {
    localStorage.setItem(INPUT_MODE_STORAGE_KEY, 'voice')
    mount(state('idle'))
    await waitFor(() => expect(bridge.onShortcut).toHaveBeenCalled())
    act(() => shortcut())
    await waitFor(() => expect(screen.getByTestId('desktop-agent-ghost')).toHaveAttribute('data-mood', 'listening'))
    act(() => { keysLeave() })
    expect(panel()).toHaveAttribute('data-view', 'pill')
    expect(screen.getByTestId('desktop-agent-voice-row')).toBeInTheDocument()
  })

  it('a press on the orb at rest opens typing with the keys, never the microphone', async () => {
    localStorage.setItem(INPUT_MODE_STORAGE_KEY, 'voice')
    mount(state('idle'))
    await ready()
    act(() => { keysLeave() })
    await viewIs('orb')
    fireEvent.click(screen.getByTestId('desktop-agent-orb'))
    await viewIs('pill')
    expect(document.activeElement).toBe(field())
    expect(fx.startVoice).not.toHaveBeenCalled()
    expect(bridge.reportState).not.toHaveBeenCalledWith(expect.objectContaining({ live: false, listening: true }))
  })

  it('a summons on the orb shows the input again', async () => {
    mount(state('idle'))
    await ready()
    act(() => { keysLeave() })
    await viewIs('orb')
    await waitFor(() => expect(bridge.onShortcut).toHaveBeenCalled())
    act(() => shortcut())
    await viewIs('pill')
    expect(document.activeElement).toBe(field())
  })

  it('the keys on the switch go to Stop listening in its place, and back to the switch, never to the page', async () => {
    mount(state('idle'))
    await ready()
    const mode = screen.getByTestId('desktop-agent-mode')
    fireEvent.keyDown(mode, { key: 'Tab' })
    act(() => { mode.focus() })
    fireEvent.keyDown(mode, { key: 'Enter' })
    fireEvent.click(mode)
    const stop = await screen.findByTestId('desktop-agent-stop-listening')
    expect(document.activeElement).toBe(stop)
    fireEvent.keyDown(stop, { key: 'Enter' })
    fireEvent.click(stop)
    await waitFor(() => expect(screen.queryByTestId('desktop-agent-stop-listening')).toBeNull())
    const back = screen.getByTestId('desktop-agent-mode')
    expect(back).toHaveAttribute('data-mode', 'voice')
    expect(document.activeElement).toBe(back)
  })

  it('the orb takes the keys when the field leaves the screen while it has them', async () => {
    mount(state('idle'))
    await ready()
    field().focus()
    expect(document.activeElement).toBe(field())
    type('press 3 in Calculator')
    enter()
    await viewIs('mark')
    const orb = screen.getByTestId('desktop-agent-mark')
    expect(orb).toHaveAccessibleName(i18nT('desktopAgent.panel.steps'))
    expect(document.activeElement).toBe(orb)
  })

  /** The options of each `focus()` on *el* since *spy* was set. */
  const focusesOn = (spy: ReturnType<typeof vi.spyOn>, el: HTMLElement) =>
    spy.mock.contexts.flatMap((ctx, i) => (ctx === el ? [spy.mock.calls[i][0] as FocusOptions | undefined] : []))

  it('after a press, the orb takes the keys the field had with no keyboard ring', async () => {
    mount(state('idle'))
    await ready()
    field().focus()
    type('press 3 in Calculator')
    const focus = vi.spyOn(HTMLElement.prototype, 'focus')
    const send = screen.getByTestId('desktop-agent-send')
    fireEvent.pointerDown(send)
    fireEvent.click(send)
    await viewIs('mark')
    const orb = screen.getByTestId('desktop-agent-mark')
    expect(document.activeElement).toBe(orb)
    expect(focusesOn(focus, orb)).toEqual([{ focusVisible: false }])
  })

  it('after a key, the orb takes the keys with its ring, to show where they went', async () => {
    mount(state('idle'))
    await ready()
    field().focus()
    type('press 3 in Calculator')
    const focus = vi.spyOn(HTMLElement.prototype, 'focus')
    enter()
    await viewIs('mark')
    const orb = screen.getByTestId('desktop-agent-mark')
    expect(document.activeElement).toBe(orb)
    expect(focusesOn(focus, orb)).toEqual([undefined])
  })

  it('the surface\'s edge rings for the field\'s focus alone, never for a control pressed inside the face', () => {
    const css = readFileSync(resolve(process.cwd(), 'src/pages/desktop-agent/desktopAgentIsland.css'), 'utf-8')
    const ring = css.split('}').find(rule => rule.includes('> [data-desktop-agent-edge]') && rule.includes('border-color: var(--ring)'))
    expect(ring).toBeDefined()
    expect(ring).toContain(':has([data-desktop-agent-field]:focus-visible)')
    expect(ring).not.toContain(':focus-within')
  })

  it('two Escapes close a session on a face with no field, and the keys stay in the panel', async () => {
    localStorage.setItem(INPUT_MODE_STORAGE_KEY, 'voice')
    const view = mount(state('idle'))
    await waitFor(() => expect(bridge.onShortcut).toHaveBeenCalled())
    act(() => shortcut())
    await waitFor(() => expect(bridge.reportState).toHaveBeenLastCalledWith(expect.objectContaining({ live: false, listening: true })))
    // A reply read aloud: the face says Reading aloud, with no field.
    act(() => { view.store.dispatch(setVoicePlaying(true)) })
    expect(screen.queryByTestId('desktop-agent-field')).toBeNull()
    escape()
    escape()
    await waitFor(() => expect(bridge.reportState).toHaveBeenLastCalledWith(expect.objectContaining({ live: false, listening: false })))
    expect(panel()).toHaveAttribute('data-view', 'pill')
  })
})

describe('desktop agent panel: the reading-aloud face', () => {
  it('its orb is Steps, closed, and a press opens the run the reply answers; listening, it is Type instead', async () => {
    localStorage.setItem(INPUT_MODE_STORAGE_KEY, 'voice')
    const view = mount(state('idle'))
    await waitFor(() => expect(bridge.onShortcut).toHaveBeenCalled())
    act(() => shortcut())
    await waitFor(() => expect(screen.getByTestId('desktop-agent-ghost')).toHaveAttribute('data-mood', 'listening'))
    expect(screen.getByTestId('desktop-agent-orb')).toHaveAccessibleName(i18nT('components.chatInput.type_label'))
    act(() => { view.store.dispatch(setVoicePlaying(true)) })
    await waitFor(() => expect(screen.getByTestId('desktop-agent-ghost')).toHaveAttribute('data-mood', 'speaking'))
    const orb = screen.getByTestId('desktop-agent-orb')
    expect(orb).toHaveAccessibleName(i18nT('desktopAgent.panel.steps'))
    expect(orb).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(orb)
    await viewIs('island')
    expect(screen.getByTestId('desktop-agent-run-row')).toBeInTheDocument()
    expect(screen.getByTestId('desktop-agent-collapse')).toHaveAttribute('aria-expanded', 'true')
    // The press opens the run and leaves the input as it was.
    expect(fx.startVoice).toHaveBeenCalledTimes(1)
    expect(bridge.reportState).toHaveBeenLastCalledWith(expect.objectContaining({ listening: true }))
  })
})

describe('desktop agent panel: the opened run says each new step', () => {
  const said = () => screen.getByTestId('desktop-agent-step-said')
  const clickInNotes = i18nT('desktopAgent.step.click', { app: 'Notes' })

  it('one polite sr-only region reads each new step; the status words stay the status line\'s', async () => {
    const view = mount(state('running'))
    await viewIs('mark')
    await openIsland()
    expect(said()).toHaveAttribute('aria-live', 'polite')
    expect(said()).toHaveClass('sr-only')
    // Before the first step the status line alone says the status words.
    expect(said()).toBeEmptyDOMElement()
    expect(screen.getByTestId('desktop-agent-status')).toHaveTextContent(i18nT('desktopAgent.panel.status_working'))
    act(() => { view.store.dispatch(appendSlotMessage({ slot: SLOT, message: tool('call-1') })) })
    await waitFor(() => expect(said()).toHaveTextContent(clickInNotes))
    // The face's one live region: the step list and the visible status words say nothing of their own.
    const island = screen.getByTestId('desktop-agent-island')
    expect([...island.querySelectorAll('[aria-live], [role="status"], [role="log"]')]).toEqual([said()])
    expect(screen.getByTestId('desktop-agent-now')).toHaveAttribute('aria-hidden', 'true')
    // A pause changes the status line and not the step: nothing is said twice.
    act(() => { view.queryClient.setQueryData(DESKTOP_AGENT_STATE_QUERY_KEY, state('paused')) })
    await waitFor(() => expect(screen.getByTestId('desktop-agent-status')).toHaveTextContent(i18nT('desktopAgent.panel.status_paused')))
    expect(said()).toHaveTextContent(clickInNotes)
  })

  it('the one-row face keeps its own announcer, the caption, and has no second one', async () => {
    const view = mount(state('running'))
    await viewIs('mark')
    act(() => { view.store.dispatch(appendSlotMessage({ slot: SLOT, message: tool('call-1') })) })
    const caption = await screen.findByTestId('desktop-agent-caption')
    expect(caption).toHaveTextContent(clickInNotes)
    expect(caption.closest('[aria-live="polite"]')).not.toBeNull()
    expect(screen.queryByTestId('desktop-agent-step-said')).toBeNull()
  })
})

describe('desktop agent panel: the working face reveals Pause', () => {
  const frame = () => screen.getByTestId('desktop-agent-frame')
  const revealed = () => screen.getByTestId('desktop-agent-mark-face').dataset.revealed
  /** What the page asked of the shell, apart from the window's size and the
   *  state it reports: its calls, not the flags it declares. */
  const asked = () => Object.entries(bridge).filter(([name, fn]) => typeof fn === 'function' && name !== 'setPanelSize' && name !== 'reportState').map(([name, fn]) => [name, fn.mock.calls.length])

  it('a hover on the frame reveals Pause, leaving hides it, and neither moves the keys nor asks the shell for them', async () => {
    mount(state('running'))
    await viewIs('mark')
    expect(revealed()).toBe('false')
    const keys = document.activeElement
    const before = asked()
    fireEvent.pointerEnter(frame(), { pointerType: 'mouse' })
    expect(await screen.findByTestId('desktop-agent-pause')).toBeInTheDocument()
    expect(revealed()).toBe('true')
    expect(document.activeElement).toBe(keys)
    expect(asked()).toEqual(before)
    fireEvent.pointerLeave(frame(), { pointerType: 'mouse' })
    await waitFor(() => expect(screen.queryByTestId('desktop-agent-pause')).toBeNull())
    expect(revealed()).toBe('false')
  })

  it('a Tab into the face reveals Pause, which pauses the run without opening it; a program\'s focus reveals nothing', async () => {
    mount(state('running'))
    await viewIs('mark')
    act(() => { screen.getByTestId('desktop-agent-mark').focus() })
    expect(revealed()).toBe('false')
    act(() => { screen.getByTestId('desktop-agent-mark').blur() })
    press({ key: 'Tab', code: 'Tab' })
    act(() => { screen.getByTestId('desktop-agent-stop').focus() })
    expect(revealed()).toBe('true')
    fireEvent.click(screen.getByTestId('desktop-agent-pause'))
    await waitFor(() => expect(api.pauseDesktopAgent).toHaveBeenCalledTimes(1))
    expect(await screen.findByTestId('desktop-agent-resume')).toBeInTheDocument()
    expect(panel()).toHaveAttribute('data-view', 'mark')
    expect(screen.queryByTestId('desktop-agent-pause')).toBeNull()
  })
})
