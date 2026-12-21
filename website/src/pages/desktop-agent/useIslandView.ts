/**
 * Which face the desktop agent's panel shows, and the caption on its run's
 * one row.
 *
 * - `orb`: the face the panel rests as, the ghost alone in a 36 pt circle.
 *   The typing face folds to it when its field loses the keys while it holds
 *   nothing but an empty field (`fold`, `IslandViewInputs.foldable`), with no
 *   timer; it stays until Escape or a summons, and a press on it opens typing
 *   again (`unfold`). A listening face never folds.
 * - `pill`: nothing runs. The one-row input (the ghost, the field, the voice
 *   switch), the listening faces of a hands-free session, and any notice.
 * - `mark`: a run is live. The orb with its ring, Stop beside it, and a
 *   caption with the newest step's words for STEP_CAPTION_MS. Also the face a
 *   run ends with: the reply's plain words as its caption for
 *   REPLY_CAPTION_MS, held while the pointer is over it (`hold`), after which
 *   the face fades and the panel hides. An ending that is not done (a refused
 *   or failed step, the run's own error) keeps its caption until the person
 *   opens it. A capture's error shows, and never makes a run not done.
 * - `island`: the opened panel. The steps, Stop and the field. A press on the
 *   run's one row opens it; its orb or Escape closes it. A card the chat waits
 *   on holds it open until it is answered, and an error during a run opens it.
 *
 * An ending is unread (`unread`) from when it shows until the person hovers,
 * presses or focuses its face (`see`) or opens the run; a done or not done
 * one stays unread after its face is gone, until a summons or a new run. A
 * summons (the shortcut, the tray's Ask) while an ending is unread opens the
 * ended run; any other summons shows the input. A live span ends on a mark
 * only when the feed changed during it: a send that went nowhere leaves an
 * earlier run's steps and reply in the feed, and those are not its ending, so
 * the pill and the field its words came back to show.
 */
import { useCallback, useEffect, useState } from 'react'
import { stripMd } from '../../components/notifications/notifMeta'
import { stepLabel, type DesktopAgentStep } from './desktopAgentSteps'

export type IslandView = 'orb' | 'pill' | 'mark' | 'island'

/** How a run that went out ended: done, stopped by the person, or not done
 *  (a refused or failed last step, the run's own error, Computer Use turned
 *  off). */
export type IslandEnding = 'done' | 'stopped' | 'not-done'

/** How long a step's words stay on the run's one row. */
export const STEP_CAPTION_MS = 4_000
/** How long the reply stays on the run's one row once the run is done. */
export const REPLY_CAPTION_MS = 8_000
/** How long the ending's face takes to fade before the panel hides. */
export const MARK_FADE_MS = 300

/** How a run ended, from the State's reason, its steps and the run's own
 *  failure shown (`IslandViewInputs.failure`). The person's Stop reads as
 *  stopped even when it failed the last step: it refuses the card that step
 *  waited on. */
export function islandEnding(reason: string, steps: readonly DesktopAgentStep[], failure: string): IslandEnding {
  if (failure) return 'not-done'
  if (reason === 'person') return 'stopped'
  if (steps.at(-1)?.failed || reason === 'computer_use_off') return 'not-done'
  return 'done'
}

/** The feed as one comparable value: the request it follows, its step count,
 *  its newest step and whether that step failed, and the reply. */
function feedMark(request: string, steps: readonly DesktopAgentStep[], reply: string): string {
  const last = steps.at(-1)
  return [request, String(steps.length), last?.id ?? '', last?.failed ? '1' : '0', reply].join('\u0000')
}

export interface IslandViewInputs {
  live: boolean
  steps: readonly DesktopAgentStep[]
  reply: string
  /** `DesktopAgentFeed.request`: the request the steps and reply follow. */
  request: string
  /** The State's run reason. */
  reason: string
  /** The run's own failure shown now, or '': it alone ends a run not done. */
  failure: string
  /** The error shown now, or '': the run's failure, else a capture's. */
  alert: string
  /** An approval or question card the run waits on is showing. */
  cardUp: boolean
  /** `useDesktopAgentPanel().summons`. */
  summons: number
  /** The typing face holds nothing but an empty field: no words, no
   *  listening, no notice. Only then does a fold show the orb. */
  foldable: boolean
  /** No fade: the system asks for reduced motion. */
  still: boolean
  /** Hides the panel (`desktopAgentAPI.hidePanel`). */
  hide: () => void
}

export function useIslandView({ live, steps, reply, request, reason, failure, alert, cardUp, summons, foldable, still, hide }: IslandViewInputs) {
  const [expanded, setExpanded] = useState(false)
  const [ending, setEnding] = useState<IslandEnding | null>(null)
  const [fading, setFading] = useState(false)
  /** The typing face lost the keys: the panel rests as the orb while it is
   *  `foldable`. */
  const [folded, setFolded] = useState(false)
  /** The ending the person has not seen yet: done or not done only. */
  const [unread, setUnread] = useState<IslandEnding | null>(null)
  /** The pointer is over the ending's face: its time to hide waits. */
  const [held, setHeld] = useState(false)

  // A run starting shows the mark; one ending leaves the mark with how it
  // ended. Taken in the render the change arrives in, so no render between
  // the run and its ending shows the pill. The ending is this span's only when
  // the feed it ends with is not the one it started on (`spanStart`): a send
  // that went nowhere ends with an earlier run's request, steps and reply
  // still in the feed, and those are not its ending. A panel that opens on a
  // live run counts its feed as that run's.
  const mark = feedMark(request, steps, reply)
  const [wasLive, setWasLive] = useState(live)
  const [spanStart, setSpanStart] = useState(live ? '' : mark)
  if (wasLive !== live) {
    setWasLive(live)
    setFading(false)
    setHeld(false)
    if (live) {
      setExpanded(false)
      setEnding(null)
      setFolded(false)
      setUnread(null)
    } else {
      const ours = mark !== spanStart && (steps.length > 0 || reply)
      const ended = ours ? islandEnding(reason, steps, failure) : null
      setEnding(ended)
      setUnread(ended === 'done' || ended === 'not-done' ? ended : null)
    }
  } else if (!live && spanStart !== mark) {
    setSpanStart(mark)
  }

  // A summons is for input: the pill, whatever the mark was showing, or, while
  // an ending is unread, the ended run opened with its field. It is taken in
  // the render it arrives in, so the face and its field are what that render
  // commits and a focus asked for with the summons lands on that field.
  const [summonsSeen, setSummonsSeen] = useState(summons)
  if (summonsSeen !== summons) {
    setSummonsSeen(summons)
    setExpanded(!live && unread !== null)
    setEnding(null)
    setFading(false)
    setFolded(false)
    setUnread(null)
    setHeld(false)
  }

  // An error during a run opens the island once; the person may close it.
  useEffect(() => { if (live && alert) setExpanded(true) }, [live, alert])

  // A finished run's mark stays REPLY_CAPTION_MS, fades, and the panel hides;
  // not while a card holds the island open or the pointer is over it.
  const fades = !live && !cardUp && !held && (ending === 'done' || ending === 'stopped')
  useEffect(() => {
    if (!fades) return
    const timer = setTimeout(() => setFading(true), REPLY_CAPTION_MS)
    return () => clearTimeout(timer)
  }, [fades])
  useEffect(() => {
    if (!fading) return
    const timer = setTimeout(() => {
      setFading(false)
      setEnding(null)
      hide()
    }, still ? 0 : MARK_FADE_MS)
    return () => clearTimeout(timer)
  }, [fading, still, hide])

  // The newest step's words, for STEP_CAPTION_MS after it lands.
  const last = live ? steps.at(-1) : undefined
  const lastId = last?.id ?? ''
  const [captionStep, setCaptionStep] = useState('')
  useEffect(() => {
    setCaptionStep(lastId)
    if (!lastId) return
    const timer = setTimeout(() => setCaptionStep(''), STEP_CAPTION_MS)
    return () => clearTimeout(timer)
  }, [lastId])

  const expand = useCallback(() => {
    setExpanded(true)
    setEnding(null)
    setFading(false)
    setUnread(null)
  }, [])
  const collapse = useCallback(() => setExpanded(false), [])
  const fold = useCallback(() => setFolded(true), [])
  const unfold = useCallback(() => setFolded(false), [])
  // The person looked at the ending: a hover, a press or a focus on its face.
  const see = useCallback(() => setUnread(null), [])
  const hold = useCallback((on: boolean) => setHeld(on), [])

  const view: IslandView = expanded || cardUp ? 'island' : live || ending ? 'mark' : folded && foldable ? 'orb' : 'pill'

  let caption = ''
  if (view === 'mark') {
    if (live) caption = last && captionStep === lastId ? stepLabel(last) : ''
    else if (ending) {
      const failedStep = steps.at(-1)?.failed ? steps.at(-1) : undefined
      caption = (reply && stripMd(reply)) || alert || (failedStep ? stepLabel(failedStep) : '')
    }
  }

  return { view, expanded: view === 'island', ending: live ? null : ending, unread, fading, caption, expand, collapse, fold, unfold, see, hold }
}

export type IslandViewState = ReturnType<typeof useIslandView>
