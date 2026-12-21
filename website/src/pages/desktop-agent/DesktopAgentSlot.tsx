/**
 * Column B of the desktop agent's panel: the 24 pt slot beside the orb. It
 * holds the one stop for what is live, or the glyph that says how something
 * ended (`orbSlot` in `orbRuling.ts` rules which).
 *
 * - Stop: a button with an edge, a small danger square and, where the row
 *   has room, the word Stop, for the whole live span, a send still on its
 *   way included. No glyph has an edge, so Stop never reads as a state light.
 *   It is the only stop drawn as a square. Once a Stop is on its way it is
 *   busy: a small spinner takes the square's place, and the button keeps its
 *   box.
 * - Stop listening and Stop reading: the listening color, a recorder's stop
 *   (a square in a circle) and the name beside it, so each reads as a stop
 *   and never as a state. Stop reading ends only the reply, so the listening
 *   goes on.
 * - A glyph (`SlotGlyph`): a check, a cross, a quiet square or a slashed
 *   microphone, a tinted circle with no edge. Decorative: the words beside it
 *   say the same. The slashed microphone is for a voice that failed or a
 *   session that ended; no control draws it.
 *
 * The run's Pause and Resume (`PauseControl`) take the slot's 24 pt circle,
 * with a quiet edge, wherever a face puts them: at the far end of the working
 * face while it is revealed, or on the opened run's current step.
 *
 * Each control's press is its own, so a face's press does not open the run
 * under it, and each carries its name as the native tooltip, drawn outside
 * the panel's small window.
 */
import type { PointerEvent as ReactPointerEvent } from 'react'
import { Check, CircleStop, LoaderCircle, MicOff, Pause, Play, Square, X, type LucideIcon } from 'lucide-react'
import { Btn, IconButton } from '../../components/ui'
import { useReducedMotion } from '../../hooks/useReducedMotion'
import { i18nT } from '../../i18n/t'
import type { OrbSlot } from './orbRuling'
import type { DesktopAgentPanel } from './useDesktopAgentPanel'
import { SET_AT_ONCE, useMotionPlays, type MotionPlay } from './desktopAgentMotion'
import { carryAs, type Carry } from './useFocusCarry'

/** A press that a control inside a face takes for itself. */
export const ownPress = (e: ReactPointerEvent) => e.stopPropagation()

/** The slot's 24 pt circle, centered in column B. */
const SLOT_BOX = 'relative inline-flex size-6 shrink-0 items-center justify-center rounded-full'

/** One turn of a small spinner, in seconds; under reduced motion the arc
 *  holds still. */
const SPINNER_TURN_S = 0.9
const spinnerPlays = (still: boolean): MotionPlay[] => [
  still
    ? { frames: { rotate: 0 }, options: SET_AT_ONCE }
    : { frames: { rotate: [0, 360] }, options: { duration: SPINNER_TURN_S, ease: 'linear', repeat: Infinity } },
]

/** A small spinner: the open ring of `LoaderCircle`, 2 pt, turning, so a
 *  still frame reads as a ring. Under reduced motion it holds still.
 *  Decorative. */
export function Spinner({ tone = 'text-accent' }: { tone?: string }) {
  const still = useReducedMotion()
  const scope = useMotionPlays<SVGSVGElement, boolean>(spinnerPlays, still)
  return (
    <span aria-hidden="true" className={`inline-flex size-3.5 ${tone}`} data-desktop-agent-spinner="">
      <LoaderCircle ref={scope} size={14} strokeWidth={2} absoluteStrokeWidth aria-hidden="true" />
    </span>
  )
}

/** Stop: one stop request per press. Its name is what a press does; the
 *  status line says Stopping, and the button is *busy* until the run answers.
 *  The danger-edged button, 24 pt tall: a circle, or with *named* the word
 *  Stop beside the square where the row has room. The word is the button's
 *  own name, so it is not read twice. */
export function StopButton({ panel, busy = panel.stopping, named = false }: { panel: DesktopAgentPanel; busy?: boolean; named?: boolean }) {
  const label = i18nT('desktopAgent.panel.stop')
  return (
    <Btn
      danger
      type="button"
      aria-label={label}
      title={label}
      aria-busy={busy || undefined}
      onPointerDown={ownPress}
      onClick={e => { e.stopPropagation(); void panel.stop() }}
      className={`h-6 shrink-0 justify-center rounded-full py-0 ${named ? 'gap-1 pr-2.5 pl-2 text-[12px] font-medium' : 'w-6 px-0'}`}
      data-desktop-agent-slot="stop"
      data-stop-busy={busy ? 'true' : 'false'}
      data-testid="desktop-agent-stop"
    >
      {busy ? <Spinner tone="text-danger" /> : <Square size={9} fill="currentColor" aria-hidden="true" />}
      {named && <span aria-hidden="true" className="whitespace-nowrap" data-testid="desktop-agent-stop-word">{label}</span>}
    </Btn>
  )
}

/** Stop listening, or Stop reading while a reply is read aloud: a
 *  recorder's stop with its name beside it, in the listening color, never
 *  the run's bare square. Stop reading ends only the reply. The name is the
 *  button's own, so it is not read twice. *carry*: what it stands in for,
 *  where its keys go when it leaves (`useFocusCarry`): the input switch, or
 *  a run row's slot. */
export function VoiceStop({ panel, carry = 'switch' }: { panel: DesktopAgentPanel; carry?: Carry }) {
  const { speaking } = panel
  const label = i18nT(speaking ? 'desktopAgent.panel.stop_voice' : 'desktopAgent.panel.stop_listening')
  return (
    <IconButton
      aria-label={label}
      title={label}
      onPointerDown={ownPress}
      onClick={e => { e.stopPropagation(); (speaking ? panel.stopReply : panel.stopListening)() }}
      {...carryAs(carry)}
      className="relative inline-flex h-6 shrink-0 items-center gap-1 rounded-full bg-accent-subtle py-0 pr-2.5 pl-1.5 text-accent hover:bg-accent-subtle hover:text-accent"
      data-desktop-agent-slot={speaking ? 'stop-reading' : 'stop-listening'}
      data-testid="desktop-agent-stop-listening"
    >
      <CircleStop size={14} strokeWidth={2.25} aria-hidden="true" data-desktop-agent-glyph="circle-stop" />
      <span aria-hidden="true" className="text-[12px] font-medium whitespace-nowrap" data-testid="desktop-agent-stop-name">{label}</span>
    </IconButton>
  )
}

/** Pause for a running run, Resume for a paused one, or nothing once a Stop
 *  is on its way. */
export function PauseControl({ panel }: { panel: DesktopAgentPanel }) {
  if (!panel.live || panel.stopping) return null
  const pauses = panel.run === 'running'
  if (!pauses && panel.run !== 'paused') return null
  const label = i18nT(pauses ? 'desktopAgent.panel.pause' : 'desktopAgent.panel.resume')
  const Icon = pauses ? Pause : Play
  return (
    <IconButton
      aria-label={label}
      title={label}
      onPointerDown={ownPress}
      onClick={e => { e.stopPropagation(); void (pauses ? panel.pause() : panel.resume()) }}
      className={`${SLOT_BOX} p-0 text-muted ring-1 ring-border-strong ring-inset hover:bg-bg-hover hover:text-text`}
      {...carryAs('slot')}
      data-testid={pauses ? 'desktop-agent-pause' : 'desktop-agent-resume'}
    >
      <Icon size={12} aria-hidden="true" />
    </IconButton>
  )
}

/** Each glyph the slot shows, and its tint. */
export const SLOT_GLYPHS: Readonly<Partial<Record<OrbSlot, { icon: LucideIcon; tone: string }>>> = Object.freeze({
  done: { icon: Check, tone: 'bg-ok-subtle text-ok-text' },
  notdone: { icon: X, tone: 'bg-danger-subtle text-danger-text' },
  stopped: { icon: Square, tone: 'bg-bg-accent text-muted' },
  'voice-failed': { icon: MicOff, tone: 'bg-danger-subtle text-danger-text' },
  'listening-stopped': { icon: MicOff, tone: 'bg-bg-accent text-muted' },
})

/** The slot's glyph for *slot*, or nothing for a slot that holds a control
 *  or nothing at all. */
export function SlotGlyph({ slot }: { slot: OrbSlot }) {
  const glyph = SLOT_GLYPHS[slot]
  if (!glyph) return null
  const Icon = glyph.icon
  const square = slot === 'stopped'
  return (
    <span aria-hidden="true" className={`${SLOT_BOX} ${glyph.tone}`} data-desktop-agent-slot={slot} data-testid="desktop-agent-slot">
      <Icon size={square ? 9 : 13} strokeWidth={2.25} fill={square ? 'currentColor' : 'none'} />
    </span>
  )
}
