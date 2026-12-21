/**
 * The desktop agent's voice faces while no run is live: one row beside the
 * orb, with the stop for the listening in the slot.
 *
 * - Listening: five level bars that follow the microphone, dots in a quiet
 *   room. Words heard take their place on one line: the request field, as
 *   wide as its words up to the widest face, so typed and heard words are
 *   one request and Enter sends them.
 * - Kept words: the one button that sends them (`TakeHeard`).
 * - Reading aloud: Stop reading, a small waveform and the words Reading
 *   aloud, then the chevron that says the orb opens the run the reply
 *   answers.
 * - Voice failed: a short word and Type instead; the full reason is the
 *   error line under the row (the page's notes).
 *
 * The status line says Listening or Reading aloud; the words heard are not
 * announced, as they change every few hundred milliseconds.
 */
import { AudioLines } from 'lucide-react'
import { Btn } from '../../components/ui'
import { i18nT } from '../../i18n/t'
import { OpenCue, TakeHeard } from './DesktopAgentGhost'
import { RequestField } from './DesktopAgentFieldRow'
import { SlotGlyph, VoiceStop } from './DesktopAgentSlot'
import type { DesktopAgentPanel } from './useDesktopAgentPanel'

/** Each bar's height in pt at full voice; every bar is a 3 pt dot in silence. */
const BAR_PEAKS = [6, 10, 14, 10, 6] as const
const BAR_REST = 3

/** The microphone's level as five bars. Decorative: the status line says
 *  Listening. */
export function LevelBars({ level }: { level: number }) {
  const lvl = Math.min(1, Math.max(0, level))
  return (
    <span aria-hidden="true" className="inline-flex h-3.5 shrink-0 items-center gap-0.5" data-testid="desktop-agent-bars">
      {BAR_PEAKS.map((peak, i) => (
        <i key={i} className="block w-0.75 rounded-full bg-accent transition-[height] duration-75" style={{ height: `${BAR_REST + (peak - BAR_REST) * lvl}px` }} />
      ))}
    </span>
  )
}

/** A listening face: a hands-free session, or one capture. *fieldRef*: the
 *  request field's ref. */
export function VoiceRow({ panel, fieldRef }: { panel: DesktopAgentPanel; fieldRef?: (el: HTMLInputElement | null) => void }) {
  const { handsFree, speaking } = panel
  let body
  if (speaking) {
    body = (
      <>
        <AudioLines size={14} className="shrink-0 text-accent" aria-hidden="true" />
        <span aria-hidden="true" className="min-w-0 max-w-59 truncate text-[13px] text-text-strong" data-testid="desktop-agent-speaking-words">
          {i18nT('desktopAgent.panel.status_speaking')}
        </span>
        <OpenCue />
      </>
    )
  } else if (handsFree.holding) {
    body = <TakeHeard words={handsFree.heard ?? ''} round={handsFree.pulse} onTake={() => { handsFree.takeHeard() }} />
  } else {
    // The words heard are the field's, as wide as they are up to the widest
    // face. While it is empty, the bars stand where they will come and are
    // the row's width: the field lies over them and takes none of its own,
    // so its unseen placeholder holds no room.
    const empty = !panel.text
    body = (
      <span className="relative inline-flex h-7 min-w-0 items-center">
        {empty && <LevelBars level={handsFree.level} />}
        <RequestField
          panel={panel}
          fieldRef={fieldRef}
          className={`h-7 max-w-63.5 border-transparent bg-transparent px-0 text-[13px] text-text-strong placeholder:text-transparent ${empty ? 'absolute inset-0 w-full' : 'min-w-6 field-sizing-content'}`}
        />
      </span>
    )
  }
  return (
    <div className={`flex h-9 items-center gap-2 pl-10 ${speaking ? 'pr-2.5' : 'pr-3.5'}`} data-testid="desktop-agent-voice-row">
      <VoiceStop panel={panel} />
      {body}
    </div>
  )
}

/** The voice failed: a short word and one action, Type instead. The full
 *  reason is the error line under the row. */
export function VoiceFailedRow({ panel }: { panel: DesktopAgentPanel }) {
  return (
    <div className="flex h-9 items-center gap-2 pr-1.5 pl-10" data-testid="desktop-agent-voice-failed">
      <SlotGlyph slot="voice-failed" />
      <span aria-hidden="true" className="text-[13px] font-medium text-text-strong">{i18nT('desktopAgent.panel.voice_failed')}</span>
      <Btn
        type="button"
        onPointerDown={e => e.stopPropagation()}
        onClick={panel.toggleMode}
        className="ml-1 h-6 shrink-0 rounded-full border-border-strong px-2.5 py-0 text-[12px] text-text hover:bg-transparent"
        data-testid="desktop-agent-type-instead"
      >
        {i18nT('components.chatInput.type_label')}
      </Btn>
    </div>
  )
}
