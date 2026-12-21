/**
 * The desktop agent's one-row faces around the orb: the orb the panel rests
 * as (`RestOrb`), a run's faces (`Mark`) and the opened run's head row
 * (`IslandHead`): column A the orb, column B the slot, column C the words.
 * Stop comes first in the DOM and the orb last, so Stop is the first tab
 * stop; the orb sits at the face's top left by position.
 *
 * A run's row holds at most three controls: Stop, one control the state
 * calls for (`runSlot`) and the orb.
 *
 * - Live: Stop in the slot for the whole span. The words are the newest
 *   step's for `STEP_CAPTION_MS`, the request on its way until the send is
 *   answered, `Paused · {step}` with Resume at the far end, or Stopping. The
 *   face's width follows its words: the surface grows as they fade in and
 *   shrinks as they fade out (`DesktopAgentSurface`). Between steps
 *   the face is the orb and Stop alone, with the state word under reduced
 *   motion, where the ring holds still. A hands-free session keeps one
 *   width: the level bars, then Stop listening at the far end when no other
 *   control holds it, never beside Stop.
 * - Every face here whose orb opens the run, live or ended, shows a small
 *   chevron after its words that says a press opens it (`OpenCue`), at rest
 *   too. The working face reveals on a hover or a Tab into it
 *   (`useOrbReveal`): the newest step (or the status words) and Pause at the
 *   far end. The reveal only adds to the far end, so Stop and the orb keep
 *   their boxes.
 * - An ending: the outcome's glyph in the slot, and its words: the reply (up
 *   to three lines), Done, Stopped, or Not done with what failed (up to three
 *   lines too). The person sees it by hovering or pressing the face or
 *   focusing its orb, and the pointer over it or a focus inside it holds its
 *   time to hide (`useEndingHold`).
 *
 * The whole face opens the run: a press anywhere on it, the words or the
 * room between them, opens it on the release, when the press began on the
 * face (`useCapsulePress`), wherever the release lands. Not on `click`: the
 * browser drops a click when what is under the pointer changed between the
 * press and the release (a caption that came, went or grew, a word that
 * changed), and the face changes as the run goes. Stop, Resume, Stop
 * listening and the Send control for kept words take their own presses.
 */
import { useEffect, useLayoutEffect, useMemo, useRef, type FocusEvent as ReactFocusEvent, type PointerEvent as ReactPointerEvent, type ReactNode, type Ref } from 'react'
import { Play } from 'lucide-react'
import { Btn } from '../../components/ui'
import { i18nT } from '../../i18n/t'
import { focusIsCarried } from '../../lib/quietFocusReturn'
import type { DesktopAgentPanel } from './useDesktopAgentPanel'
import type { OrbSlot } from './orbRuling'
import { OpenCue, OrbButton, TakeHeard } from './DesktopAgentGhost'
import { ownPress, PauseControl, SlotGlyph, StopButton, VoiceStop } from './DesktopAgentSlot'
import { LevelBars } from './DesktopAgentVoiceRow'
import { NewButton } from './DesktopAgentFieldRow'
import { carryAs } from './useFocusCarry'
import type { IslandViewState } from './useIslandView'

/** A press the face takes: on the face, or on the still copy of it the
 *  surface shows while the face changes (`DesktopAgentSurface`'s
 *  `coverPress`). */
export interface CapsulePress {
  onPointerDown: (e: ReactPointerEvent<Element>) => void
}

/** Opens on the release of a primary press that began on the face, wherever
 *  the release lands: the document hears it, so it still opens when the
 *  caption under the pointer left, or the face changed to another, before the
 *  release. A cancelled press opens nothing, and a newer press replaces one
 *  still held. */
export function useCapsulePress(open: () => void): CapsulePress {
  const opener = useRef(open)
  useLayoutEffect(() => { opener.current = open }, [open])
  /** Ends the press still held, or null. */
  const held = useRef<(() => void) | null>(null)
  useEffect(() => () => { held.current?.() }, [])
  return useMemo(() => ({
    onPointerDown: (e: ReactPointerEvent<Element>) => {
      held.current?.()
      held.current = null
      if (e.button !== 0) return
      const id = e.pointerId
      const listening = new AbortController()
      const end = (ev: PointerEvent) => {
        if (ev.pointerId !== id) return
        listening.abort()
        if (ev.type === 'pointerup') opener.current()
      }
      const options = { capture: true, signal: listening.signal }
      const doc = e.currentTarget.ownerDocument
      doc.addEventListener('pointerup', end, options)
      doc.addEventListener('pointercancel', end, options)
      const stop = () => listening.abort()
      listening.signal.addEventListener('abort', () => { if (held.current === stop) held.current = null })
      held.current = stop
    },
  }), [])
}

/** The orb the panel rests as: the ghost alone. A press, Space or Enter opens
 *  typing, never the microphone. */
export function RestOrb({ onOpen, orbRef }: { onOpen: () => void; orbRef?: Ref<HTMLButtonElement> }) {
  return (
    <div className="relative size-9" data-testid="desktop-agent-rest">
      <OrbButton label={i18nT('desktopAgent.ask')} onPress={onOpen} orbRef={orbRef} testId="desktop-agent-orb" />
    </div>
  )
}

/** What holds an ending's time to hide, on its face. */
interface EndingHold {
  onPointerEnter: () => void
  onPointerLeave: () => void
  onFocus: (e: ReactFocusEvent<HTMLElement>) => void
  onBlur: (e: ReactFocusEvent<HTMLElement>) => void
}

/** Holds an ending's time to hide while the pointer is over its face or a
 *  focus is inside it, and lets it go once neither is. Either one also sees
 *  the ending. Only the person's focus counts, a Tab's or a press's: one the
 *  panel carries there (`carryFocus`, when the control that had the keys
 *  left) neither holds nor sees it, so the ending still fades and stays
 *  unread. A focus that moves to another element of the face keeps the
 *  hold; one that leaves the face lets it go. Each new *ending* starts with
 *  neither, as the view's own hold does. */
function useEndingHold(view: IslandViewState, ending: IslandViewState['ending']): EndingHold {
  const { see, hold } = view
  const over = useRef({ pointer: false, focus: false })
  useEffect(() => { over.current = { pointer: false, focus: false } }, [ending])
  return useMemo(() => {
    const set = (part: 'pointer' | 'focus', on: boolean) => {
      over.current[part] = on
      hold(over.current.pointer || over.current.focus)
    }
    return {
      onPointerEnter: () => { see(); set('pointer', true) },
      onPointerLeave: () => set('pointer', false),
      onFocus: (e: ReactFocusEvent<HTMLElement>) => {
        if (focusIsCarried(e.target)) return
        see()
        set('focus', true)
      },
      onBlur: (e: ReactFocusEvent<HTMLElement>) => {
        const to = e.relatedTarget
        if (!(to instanceof Node && e.currentTarget.contains(to))) set('focus', false)
      },
    }
  }, [see, hold])
}

/** Whether the run's face can reveal Pause: a run that runs, with no Stop on
 *  its way, no send on its way and no hands-free session on the face. */
export function revealsPause(panel: DesktopAgentPanel, stopping: boolean): boolean {
  return panel.live && panel.run === 'running' && !stopping && !panel.sending && !panel.handsFree.open && !panel.handsFree.holding
}

/** The one control a run's row holds beside Stop and the orb. */
export type RunSlot = 'take' | 'resume' | 'pause' | 'stop-listening' | null

/**
 * What a run's row holds beside Stop and the orb: at most one control, the
 * first that applies.
 *
 * 1. Send what you said, while kept words show.
 * 2. Resume, while the run is paused.
 * 3. Pause, while it runs: on the run's face once it is revealed; on the
 *    opened run's head row (*opened*), where a step row may hold it instead.
 * 4. Stop listening, while a hands-free session is open: on the run's face
 *    only, since the opened run keeps it on its field row.
 *
 * None once a Stop is on its way (*stopping*), or for a run that is over,
 * past kept words.
 */
export function runSlot(panel: DesktopAgentPanel, { stopping, revealed = false, opened = false }: { stopping: boolean; revealed?: boolean; opened?: boolean }): RunSlot {
  if (panel.handsFree.holding) return 'take'
  if (!panel.live || stopping) return null
  if (panel.run === 'paused') return 'resume'
  if (panel.run === 'running' && (opened || revealed)) return 'pause'
  if (!opened && panel.handsFree.open) return 'stop-listening'
  return null
}

/** The words of a live face, in column C. *status*: the run's status words;
 *  *revealed*: the face shows its Pause. */
function LiveWords({ panel, view, status, still, step, stopping, revealed }: { panel: DesktopAgentPanel; view: IslandViewState; status: string; still: boolean; step: string; stopping: boolean; revealed: boolean }) {
  if (panel.handsFree.holding) return <TakeHeard words={panel.handsFree.heard ?? ''} round={panel.handsFree.pulse} onTake={() => { panel.handsFree.takeHeard() }} />
  // A step's words are heard as each lands; the status line says the rest.
  if (view.caption) return <span className="min-w-0 truncate text-[13px] text-text" data-testid="desktop-agent-caption">{view.caption}</span>
  // The words on their way stay beside Stop until the send is answered; then
  // they leave as the surface shrinks to what stays (`DesktopAgentSurface`).
  if (panel.sending && panel.sendingWords) return <span aria-hidden="true" className="min-w-0 truncate text-[13px] text-muted" data-testid="desktop-agent-chip-word">{panel.sendingWords}</span>
  if (panel.run === 'paused' && !stopping) {
    // One line of whole words: the step's words the row has no room for wrap
    // out of sight, so a word is never cut, and with no room for its first
    // word the face says Paused alone. The chevron opens the run, where the
    // step is in full. The dot keeps to the first word.
    return (
      <span aria-hidden="true" className="h-4.5 min-w-0 overflow-hidden text-[13px] leading-4.5 whitespace-normal" data-testid="desktop-agent-chip-word">
        <span className="font-medium text-warn-text">{i18nT('desktopAgent.panel.status_paused')}</span>
        {step && <span className="text-muted"> ·&nbsp;{step}</span>}
      </span>
    )
  }
  if (stopping) return <span aria-hidden="true" className="min-w-0 truncate text-[13px] font-medium text-text-strong" data-testid="desktop-agent-chip-word">{i18nT('desktopAgent.panel.status_stopping')}</span>
  // Revealed, the face shows the newest step, or the status words before
  // the first. Both are heard elsewhere: the step as it landed, the status
  // on the status line.
  if (revealed) return <span aria-hidden="true" className="min-w-0 truncate text-[13px] text-text" data-testid="desktop-agent-chip-word">{step || status}</span>
  // The ring holds still under reduced motion, so the state shows in words.
  if (still) return <span aria-hidden="true" className="min-w-0 truncate text-[13px] text-text" data-testid="desktop-agent-chip-word">{status}</span>
  return null
}

/** The words of an ending, in column C: the reply, or how it ended. */
function EndingWords({ view }: { view: IslandViewState }) {
  const { ending, caption } = view
  if (ending === 'done') {
    if (caption) return <div className="line-clamp-3 text-[13px] leading-[18px] text-text" data-testid="desktop-agent-caption">{caption}</div>
    return <span aria-hidden="true" className="text-[13px] font-medium text-text-strong" data-testid="desktop-agent-chip-word">{i18nT('desktopAgent.panel.status_done')}</span>
  }
  if (ending === 'stopped') return <span aria-hidden="true" className="text-[13px] text-text" data-testid="desktop-agent-chip-word">{i18nT('desktopAgent.panel.status_stopped')}</span>
  const notDone = <span aria-hidden="true" className="font-medium text-danger-text" data-testid="desktop-agent-chip-word">{i18nT('desktopAgent.panel.step_not_done')}</span>
  if (!caption) return <span className="text-[13px]">{notDone}</span>
  // The reason reads in full, up to three lines, as a reply does.
  return (
    <div className="line-clamp-3 text-[13px] leading-[18px]">
      {notDone}
      <span className="text-muted" data-testid="desktop-agent-caption">{` · ${caption}`}</span>
    </div>
  )
}

export interface MarkProps {
  panel: DesktopAgentPanel
  view: IslandViewState
  /** What column B holds (`orbSlot`). */
  slot: OrbSlot
  /** The run's status words. */
  status: string
  /** The words of the run's newest step, or empty. */
  step: string
  /** A Stop is on the way to the live run, this panel's or one the State
   *  reports. */
  stopping: boolean
  still: boolean
  press: CapsulePress
  /** The pointer or the keyboard reveals the face (`useOrbReveal`): a
   *  working face then shows its Pause. */
  revealed?: boolean
  orbRef?: Ref<HTMLButtonElement>
}

/** A run's one-row face, live or ended. */
export function Mark({ panel, view, slot, status, step, stopping, still, press, revealed: revealing = false, orbRef }: MarkProps) {
  const { live } = panel
  const ending = live ? null : view.ending
  // A session during a run keeps one width, with its stop at the far end.
  const session = live && panel.handsFree.open
  // A reply, or a not done ending's reason, takes up to three lines.
  const wraps = (ending === 'done' || ending === 'not-done') && Boolean(view.caption)
  const resume = live && panel.run === 'paused' && !stopping
  const revealed = revealing && revealsPause(panel, stopping)
  const control = live ? runSlot(panel, { stopping, revealed }) : null
  // Stop's word needs room the row has only without another named control
  // (Resume, or a session's bars and Stop listening): there it is the circle.
  const stopNamed = !session && !resume
  const words = live ? <LiveWords panel={panel} view={view} status={status} still={still} step={step} stopping={stopping} revealed={revealed} /> : <EndingWords view={view} />
  const seen = ending ? view.see : undefined
  const holds = useEndingHold(view, ending)
  const row = wraps
    ? 'relative py-2.25 pr-7 pl-18'
    : `flex h-9 items-center gap-2 pl-10 ${resume || session || revealed ? 'pr-1.5' : 'pr-2.5'}`
  return (
    // eslint-disable-next-line jsx-a11y/no-static-element-interactions -- the focus handlers only hold an ending's time to hide while a focus is inside it; the orb, a button, is the face's keyboard control
    <div
      className={`relative flex cursor-pointer flex-col ${session ? 'w-75' : 'max-w-85'}`}
      onPointerDown={e => { seen?.(); press.onPointerDown(e) }}
      onPointerEnter={ending ? holds.onPointerEnter : undefined}
      onPointerLeave={ending ? holds.onPointerLeave : undefined}
      onFocus={ending ? holds.onFocus : undefined}
      onBlur={ending ? holds.onBlur : undefined}
      data-testid="desktop-agent-mark-face"
      data-ending={view.ending ?? ''}
      data-fading={view.fading ? 'true' : 'false'}
      data-revealed={revealed ? 'true' : 'false'}
    >
      <div className={row} data-testid="desktop-agent-chip">
        {wraps ? <span className="absolute top-1.5 left-10"><SlotGlyph slot={slot} /></span> : live ? <StopButton panel={panel} busy={stopping} named={stopNamed} /> : <SlotGlyph slot={slot} />}
        <span className="contents" aria-live={ending === 'stopped' ? undefined : 'polite'}>{words}</span>
        {/* The orb opens the run: said here at rest, by a chevron after the
            words, at their first line when they wrap. */}
        <OpenCue className={wraps ? 'absolute top-3 right-3' : ''} />
        {control === 'pause' && <PauseControl panel={panel} />}
        {(resume || session) && <span className="min-w-0 flex-1" />}
        {session && !panel.handsFree.holding && <LevelBars level={panel.handsFree.level} />}
        {control === 'resume' && (
          <Btn
            type="button"
            onPointerDown={ownPress}
            onClick={e => { e.stopPropagation(); void panel.resume() }}
            className="h-6 shrink-0 gap-1 rounded-full border-none bg-accent-subtle px-2.5 py-0 text-[12px] font-medium text-accent hover:bg-accent-subtle"
            {...carryAs('slot')}
            data-testid="desktop-agent-resume"
          >
            <Play size={10} fill="currentColor" aria-hidden="true" />
            {i18nT('desktopAgent.panel.resume')}
          </Btn>
        )}
        {control === 'stop-listening' && <VoiceStop panel={panel} carry="slot" />}
      </div>
      <OrbButton label={i18nT('desktopAgent.panel.steps')} onPress={view.expand} expanded={false} orbRef={orbRef} testId="desktop-agent-mark" />
    </div>
  )
}

export interface IslandHeadProps {
  panel: DesktopAgentPanel
  view: IslandViewState
  slot: OrbSlot
  status: string
  /** The words of the run's newest step, or empty. */
  step: string
  stopping: boolean
  /** Pause or Resume (`PauseControl`). */
  control: ReactNode
  orbRef?: Ref<HTMLButtonElement>
}

/** The opened run's head row: Stop or how the run ended in the slot, the
 *  status words, the one control `runSlot` gives the row (kept words take the
 *  words' place; Pause or Resume otherwise), and New once the
 *  run is over; the orb (Steps, open) closes it. *step*: the words of the
 *  run's newest step, which a screen reader hears as each lands while the run
 *  is live; the status line says the status words. */
export function IslandHead({ panel, view, slot, status, step, stopping, control, orbRef }: IslandHeadProps) {
  const { live, feed } = panel
  const over = !live && (feed.steps.length > 0 || !!feed.reply)
  const holds = runSlot(panel, { stopping, opened: true })
  return (
    <div className="relative flex h-9 shrink-0 items-center gap-2 pr-1.5 pl-10" data-testid="desktop-agent-run-row">
      {live ? <StopButton panel={panel} busy={stopping} named /> : <SlotGlyph slot={slot} />}
      {holds === 'take' ? (
        <>
          <TakeHeard words={panel.handsFree.heard ?? ''} round={panel.handsFree.pulse} onTake={() => { panel.handsFree.takeHeard() }} />
          <span className="min-w-0 flex-1" />
        </>
      ) : (
        // The status line says the same words.
        <span className="min-w-0 flex-1 truncate text-[13px] text-muted" aria-hidden="true" data-testid="desktop-agent-now">{status}</span>
      )}
      {(holds === 'pause' || holds === 'resume') && control}
      {over && <NewButton onNew={panel.startNew} />}
      <OrbButton label={i18nT('desktopAgent.panel.steps')} onPress={view.collapse} expanded orbRef={orbRef} testId="desktop-agent-collapse" />
      {/* The face's one announcer for steps: each new step's words. */}
      <span className="sr-only" aria-live="polite" data-testid="desktop-agent-step-said">{live ? step : ''}</span>
    </div>
  )
}
