/**
 * The Kiro ghost on the desktop agent's panel, and the ring around it. Its
 * pose is the panel's state at a glance (`desktopAgentIsland.ts`); a new pose
 * settles in with a short fade and scale over the pose it replaces, which
 * fades out as it comes in, so the orb never shows no ghost. At work the
 * ghost bobs 1.5 pt.
 * The ring (`OrbRing`) has its own shape for each state
 * (`orbRuling.ts`), drawn by desktopAgentIsland.css, and its motion here
 * (`ringPlays`, played through `desktopAgentMotion.ts`); each animated ring
 * rests in a still form under reduced motion, where nothing bobs either.
 *
 * The art and the ring are one element on the panel's surface
 * (`SurfaceGhost`), in the orb's 36 pt spot at the surface's top left, so
 * they stay put while the surface changes around them. Each face puts its own
 * control in that spot, under the art (`OrbButton`): Ask Kiro Crew on the orb
 * the panel rests as, Type instead while it listens, and Steps on a run's
 * faces, which opens the run, or closes it once open. The typing face has
 * room only there. A face whose orb opens the run says so with a small
 * chevron after its words (`OpenCue`), at rest as well as revealed.
 */
import { useEffect, type CSSProperties, type ReactNode, type Ref } from 'react'
import { AnimatePresence, motion, steps, useAnimationControls, useIsPresent } from 'framer-motion'
import { ArrowUp, ChevronDown, Circle } from 'lucide-react'
import { GHOST_POSE_URLS } from '../../components/GhostPoses'
import { Btn, IconButton } from '../../components/ui'
import { useReducedMotion } from '../../hooks/useReducedMotion'
import { i18nT } from '../../i18n/t'
import { GHOST_POSE, type GhostMood } from './desktopAgentIsland'
import type { OrbRing as OrbRingKind } from './orbRuling'
import { FOLLOW_UP_MS } from './handsFree'
import { SET_AT_ONCE, useMotionPlays, useSummonEntrance, type MotionPlay } from './desktopAgentMotion'
import { carryAs } from './useFocusCarry'

/** The working ghost's bob: 1.5 pt up and back over 2.4 s, inside the orb,
 *  as long as the work lasts. */
const BOB_PT = 1.5
const BOB_S = 2.4
const bobPlays = (on: boolean): MotionPlay[] => [
  on ? { frames: { y: [0, -BOB_PT, 0] }, options: { duration: BOB_S, ease: 'easeInOut', repeat: Infinity } } : { frames: { y: 0 }, options: SET_AT_ONCE },
]

/** The box the art bobs in, while *on*. It stays mounted either way, so the
 *  art in it is never drawn anew when the work starts or ends. */
function GhostBob({ on, children }: { on: boolean; children: ReactNode }) {
  const scope = useMotionPlays<HTMLSpanElement, boolean>(bobPlays, on)
  return <span ref={scope} className="inline-flex" data-desktop-agent-bob="" data-testid={on ? 'desktop-agent-ghost-bob' : undefined}>{children}</span>
}

/** A new pose's way in, and the way out of the pose it replaces: the same
 *  time and easing, so the two always add up to one ghost. */
const POSE_CHANGE = { duration: 0.18, ease: [0.16, 1, 0.3, 1] } as const

/** One pose of the art. It adds up with the pose it replaces (`plus-lighter`,
 *  in the art's own group), so the change is a dissolve; the pose on its way
 *  out names nothing. */
function Pose({ mood, still }: { mood: GhostMood; still: boolean }) {
  const present = useIsPresent()
  return (
    <motion.img
      src={GHOST_POSE_URLS[GHOST_POSE[mood]]}
      alt=""
      aria-hidden="true"
      draggable={false}
      className="col-start-1 row-start-1 size-5.5 select-none mix-blend-plus-lighter"
      data-testid={present ? 'desktop-agent-ghost' : undefined}
      data-mood={mood}
      initial={still ? false : { opacity: 0, scale: 0.85 }}
      animate={{ opacity: 1, scale: 1 }}
      exit={{ opacity: 0 }}
      transition={POSE_CHANGE}
    />
  )
}

/** The pose art for *mood*, 22 pt. Decorative: the status line says the same
 *  in words. *bob*: the run's working indicator, as long as the work lasts.
 *  The pose the art shows first is there at once, and under reduced motion
 *  each new pose takes the old one's place in the same frame. */
function GhostArt({ mood, still, bob, pulse }: { mood: GhostMood; still: boolean; bob: boolean; pulse: number }) {
  return (
    <GhostPulse pulse={pulse} still={still}>
      <GhostBob on={bob && !still}>
        <span className="isolate inline-grid" data-testid="desktop-agent-ghost-poses">
          {still ? (
            <Pose key={mood} mood={mood} still />
          ) : (
            <AnimatePresence initial={false}>
              <Pose key={mood} mood={mood} still={false} />
            </AnimatePresence>
          )}
        </span>
      </GhostBob>
    </GhostPulse>
  )
}

/** One short pulse each time *pulse* counts up: a swell, or a dim under
 *  reduced motion. The art inside stays mounted. */
function GhostPulse({ pulse, still, children }: { pulse: number; still: boolean; children: ReactNode }) {
  const controls = useAnimationControls()
  useEffect(() => {
    if (!pulse) return
    void controls.start(still ? { opacity: [1, 0.4, 1] } : { scale: [1, 1.25, 1] }, { duration: 0.45, ease: 'easeInOut' })
  }, [pulse, still, controls])
  return (
    <motion.span className="inline-flex" animate={controls} data-testid="desktop-agent-ghost-pulse" data-pulse={pulse}>
      {children}
    </motion.span>
  )
}

/** The hearing ring's width for a microphone *level* (0 to 1): 2 pt in a
 *  quiet room, 4 pt at full voice. */
export function hearingWidth(level: number): number {
  return 2 + 2 * Math.min(1, Math.max(0, level))
}

/** The ring's top, in degrees: its dashes and arcs start at 12 o'clock. */
const RING_TOP = -90
/** The ring's length, 2 pi times its 14.5 pt radius, in the units of its
 *  24-unit box drawn at 36 pt (1.5 pt each): the dash the done ring draws
 *  closed. */
const RING_LENGTH = 60.74
/** One turn, in seconds, of each ring that turns. */
const RING_TURN_S: Partial<Record<OrbRingKind, number>> = { sending: 0.7, working: 1.1, stopping: 3 }
/** The listening ring breathes from .55 to full over 1.8 s, and back. */
const BREATHE_S = 1.8
/** The done ring draws closed in 0.5 s. */
const DRAW_S = 0.5
/** A card's attention ring beats twice on arrival, 300 ms each. */
const BEAT_S = 0.3
const BEAT_SCALE = 1.08

/** What the ring plays: its own motion for each state, or none at all
 *  under reduced motion, where every ring rests in its still form. */
type RingMotion = OrbRingKind | 'still'

/** The ring's plays for *kind*, one per value, each value set back where
 *  the state does not move it: the arc turns, the attention ring beats, the
 *  listening ring breathes, the done ring draws closed. */
function ringPlays(kind: RingMotion): MotionPlay[] {
  const turn = kind === 'still' ? undefined : RING_TURN_S[kind]
  return [
    turn
      ? { frames: { rotate: [RING_TOP, RING_TOP + 360] }, options: { duration: turn, ease: 'linear', repeat: Infinity } }
      : { frames: { rotate: RING_TOP }, options: SET_AT_ONCE },
    kind === 'attention'
      ? { frames: { scale: [1, BEAT_SCALE, 1] }, options: { duration: BEAT_S, ease: 'easeInOut', repeat: 1 } }
      : { frames: { scale: 1 }, options: SET_AT_ONCE },
    kind === 'listening'
      ? { frames: { opacity: [0.55, 1] }, options: { duration: BREATHE_S, ease: 'easeInOut', repeat: Infinity, repeatType: 'reverse' } }
      : { frames: { opacity: 1 }, options: SET_AT_ONCE },
    kind === 'done'
      ? { part: 'circle', frames: { strokeDashoffset: [RING_LENGTH, 0] }, options: { duration: DRAW_S, ease: 'easeOut' } }
      : { part: 'circle', frames: { strokeDashoffset: 0 }, options: SET_AT_ONCE },
  ]
}

/** The ring around the ghost: a 2 pt circle of radius 14.5 pt in the orb's
 *  36 pt, so its outer edge stays 1.5 pt inside the face's edge. It is
 *  lucide's `Circle` at 36 pt. Its shape for each state is
 *  desktopAgentIsland.css's, its motion is `ringPlays`; *still* puts it in
 *  its still form. Nothing for `none`. Decorative: the face's words or a
 *  control say the same. */
export function OrbRing({ ring, level = 0, still }: { ring: OrbRingKind; level?: number; still: boolean }) {
  const plays: RingMotion = still ? 'still' : ring
  const scope = useMotionPlays<SVGSVGElement, RingMotion>(ringPlays, plays)
  if (ring === 'none') return null
  const style = ring === 'hearing' ? ({ '--da-ring-w': `${hearingWidth(level)}px` } as CSSProperties) : undefined
  // The done ring starts open, so its first frame does not show it closed
  // before it draws: its circle takes the offset from the box.
  return (
    <Circle
      ref={scope}
      size={36}
      aria-hidden="true"
      className="pointer-events-none absolute inset-0 size-9"
      style={style}
      strokeDashoffset={plays === 'done' ? RING_LENGTH : 0}
      data-desktop-agent-ring=""
      data-ring={ring}
      data-still={still ? 'true' : 'false'}
      data-testid="desktop-agent-ring"
    />
  )
}

export interface SurfaceGhostProps {
  mood: GhostMood
  still: boolean
  /** The working ghost bobs. */
  bob?: boolean
  /** Counts the pulses asked for; 0 is none. */
  pulse?: number
  ring?: OrbRingKind
  /** The microphone's level, 0 to 1, for the hearing ring. */
  level?: number
  /** Counts the summons (`DesktopAgentPanel.summons`); 0 is none. */
  summons?: number
}

/** The ghost and its ring on the surface, over each face's control in the
 *  orb's spot. Clicks go through them to that control. Each summons brings
 *  them in, 6 pt down and from .6 of their size about the orb's center
 *  (`useSummonEntrance`), while the surface takes the face's size. Nothing
 *  measures this spot, so the move never changes the size the window is
 *  told. */
export function SurfaceGhost({ mood, still, bob = false, pulse = 0, ring = 'none', level = 0, summons = 0 }: SurfaceGhostProps) {
  const entrance = useSummonEntrance<HTMLSpanElement>(summons, still)
  return (
    <span ref={entrance} aria-hidden="true" className="pointer-events-none absolute top-0 left-0 z-10 inline-flex size-9 items-center justify-center" data-testid="desktop-agent-ghost-spot" data-desktop-agent-ghost-spot="">
      <OrbRing ring={ring} level={level} still={still} />
      <GhostArt mood={mood} still={still} bob={bob} pulse={pulse} />
    </span>
  )
}

/** A control in the orb's spot: a 36 pt circle under the ghost's art, named
 *  for what a press does. It sits at the face's top left by position, so it
 *  can come last in the face's order (after Stop). Its press is its own. */
export function OrbButton({ label, onPress, expanded, orbRef, testId }: { label: string; onPress: () => void; expanded?: boolean; orbRef?: Ref<HTMLButtonElement>; testId: string }) {
  return (
    <IconButton
      ref={orbRef}
      aria-label={label}
      aria-expanded={expanded}
      title={label}
      onPointerDown={e => e.stopPropagation()}
      onClick={e => { e.stopPropagation(); onPress() }}
      className="absolute top-0 left-0 size-9 rounded-full p-0 hover:bg-transparent"
      data-desktop-agent-orb=""
      data-testid={testId}
    />
  )
}

/** The small chevron after a face's words that says a press opens the run:
 *  on every face whose orb opens it, at rest too. Decorative: the orb's name
 *  and its `aria-expanded` say the same. */
export function OpenCue({ className = '' }: { className?: string }) {
  return <ChevronDown size={11} className={`shrink-0 text-muted ${className}`} aria-hidden="true" data-testid="desktop-agent-open-cue" />
}

/** The kept-words line runs out over the `FOLLOW_UP_MS` the words are kept;
 *  under reduced motion it steps once a second. */
const DRAIN_STEPS = steps(Math.round(FOLLOW_UP_MS / 1000), 'end')
const drainPlays = (still: boolean): MotionPlay[] => [
  { frames: { scaleX: [1, 0] }, options: { duration: FOLLOW_UP_MS / 1000, ease: still ? DRAIN_STEPS : 'linear' } },
]

/** The 2 pt line under kept words. Decorative. */
function DrainLine({ still }: { still: boolean }) {
  const scope = useMotionPlays<HTMLSpanElement, boolean>(drainPlays, still)
  return (
    <span
      ref={scope}
      aria-hidden="true"
      className="pointer-events-none absolute inset-x-2 -bottom-1 h-0.5 origin-left rounded-full bg-accent/45"
      data-desktop-agent-drain=""
      data-still={still ? 'true' : 'false'}
      data-testid="desktop-agent-take-heard-expiry"
    />
  )
}

/** While words the session judged not meant for the agent are kept, the one
 *  control that takes them as meant for it: Send with the kept words, quoted,
 *  which are its name, so the press sends words the person can read, and a
 *  small accent arrow. Beside it, for a screen reader only, Not sent is its
 *  status. A 2 pt line under it runs out over the `FOLLOW_UP_MS` the words
 *  are kept, starting again with each *round* (a new hold); under reduced
 *  motion it steps once a second. A long quote is cut short on screen and
 *  kept whole in the name and the native tooltip. Its press is its own, so a
 *  face's own press does not open the run under it. Gone with its press, it
 *  leaves its keys to the control in a run row's slot, and it never takes a
 *  slot's keys (`useFocusCarry`). */
export function TakeHeard({ words, round, onTake }: { words: string; round: number; onTake: () => void }) {
  const still = useReducedMotion()
  const name = i18nT('desktopAgent.panel.take_heard_words', { words })
  return (
    <span className="relative inline-flex min-w-0 shrink" data-testid="desktop-agent-take-heard-room">
      <Btn
        type="button"
        title={name}
        aria-label={name}
        onPointerDown={e => e.stopPropagation()}
        onClick={e => { e.stopPropagation(); onTake() }}
        className="h-6.5 min-w-0 max-w-59 gap-1.5 rounded-full border-none bg-accent-subtle py-0 pr-1 pl-2.75 text-[13px] font-medium text-accent hover:bg-accent-subtle"
        {...carryAs('take')}
        data-testid="desktop-agent-take-heard"
      >
        <motion.span
          className="min-w-0 truncate"
          initial={still ? false : { opacity: 0, x: -4 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ duration: 0.18, ease: [0.16, 1, 0.3, 1] }}
          data-testid="desktop-agent-take-heard-words"
        >
          {name}
        </motion.span>
        <span aria-hidden="true" className="inline-flex size-5 shrink-0 items-center justify-center rounded-full bg-accent text-accent-fg">
          <ArrowUp size={11} strokeWidth={2.5} />
        </span>
      </Btn>
      <span className="sr-only" role="status" data-testid="desktop-agent-take-heard-held">{i18nT('desktopAgent.panel.not_sent')}</span>
      <DrainLine key={round} still={still} />
    </span>
  )
}
