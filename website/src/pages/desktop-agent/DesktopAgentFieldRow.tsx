/**
 * The desktop agent panel's request field and what sits beside it, on the
 * typing face and at the foot of the opened run.
 *
 * - The typing face is 236 pt wide; the first time its words pass the field's
 *   width, as the field lays them out with what shares its row (Send comes
 *   with the first word), it takes the widest face, 340 pt, and then scrolls.
 *   Words typed, pasted, heard or given back by a refused send are measured
 *   alike. Its left edge stays, so the text never slides. An empty field
 *   gives the narrow face back.
 * - Send comes in once there are words. New leaves the last chat. In one
 *   slot, the switch to the other input, or Stop listening while a session
 *   listens (the switch stays on Command+D).
 * - The field losing the keys to something outside the panel is the face's
 *   to judge (`onLeave`): an empty typing face folds to the orb.
 */
import { useCallback, useLayoutEffect, useRef, useState } from 'react'
import { ArrowUp, Keyboard, Mic, SquarePen } from 'lucide-react'
import { Btn, IconButton, Input, SendBtn } from '../../components/ui'
import { useImeGuard } from '../../hooks/useImeGuard'
import { i18nT } from '../../i18n/t'
import type { DesktopAgentPanel } from './useDesktopAgentPanel'
import { VoiceStop } from './DesktopAgentSlot'
import { carryAs } from './useFocusCarry'

/** The typing face's two widths, in pt, and its width while the grants
 *  card shows under it. */
export const FIELD_FACE_NARROW = 236
export const FIELD_FACE_WIDE = 340
export const FIELD_FACE_GRANTS = 300

/** New: leaves the last chat, so the next request starts a new one. Its word
 *  shows beside the icon. */
export function NewButton({ onNew }: { onNew: () => void }) {
  return (
    <Btn
      type="button"
      onClick={onNew}
      onPointerDown={e => e.stopPropagation()}
      className="h-6 shrink-0 gap-1 rounded-full border-transparent px-2 text-[12px] text-muted hover:border-transparent hover:text-text"
      data-testid="desktop-agent-new"
    >
      <SquarePen size={12} aria-hidden="true" />
      {i18nT('desktopAgent.panel.new')}
    </Btn>
  )
}

/** Whether *to*, the element taking the keys, is outside the panel's surface. */
const leavesPanel = (to: EventTarget | null) => !(to instanceof Element && to.closest('[data-desktop-agent-surface]'))

export interface RequestFieldProps {
  panel: DesktopAgentPanel
  className: string
  /** The field lost the keys to something outside the panel. */
  onLeave?: () => void
  /** The field's ref; `panel.fieldRef` when not given. */
  fieldRef?: (el: HTMLInputElement | null) => void
}

/** The request field: its words are the request, typed or heard. Enter
 *  sends them. While a session listens, its placeholder says whether a
 *  reply is read aloud. */
export function RequestField({ panel, className, onLeave, fieldRef }: RequestFieldProps) {
  const ime = useImeGuard()
  const { listening, speaking } = panel
  const placeholder = i18nT(listening ? (speaking ? 'desktopAgent.panel.status_speaking' : 'desktopAgent.panel.status_listening') : 'desktopAgent.ask')
  return (
    <Input
      ref={fieldRef ?? panel.fieldRef}
      className={className}
      aria-label={i18nT('desktopAgent.ask')}
      placeholder={placeholder}
      value={panel.text}
      onChange={e => {
        panel.setText(e.target.value)
        panel.voice.noteComposerValue(e.target.value)
      }}
      onBeforeInput={() => panel.voice.noteUserInput()}
      {...ime.bindEnter<HTMLInputElement>({
        onEnter: () => { void panel.submit() },
        onBlur: e => { if (leavesPanel(e.relatedTarget)) onLeave?.() },
      })}
      data-testid="desktop-agent-field"
      data-desktop-agent-field=""
    />
  )
}

export interface FieldRowProps {
  panel: DesktopAgentPanel
  /** At the foot of the opened run, under a hairline; else the typing face. */
  foot?: boolean
  onNew?: () => void
  /** The field lost the keys to something outside the panel. */
  onLeave?: () => void
  /** The field's ref; `panel.fieldRef` when not given. */
  fieldRef?: (el: HTMLInputElement | null) => void
  /** The typing face's least width, in pt, for what shows under it. */
  atLeast?: number
}

export function FieldRow({ panel, foot = false, onNew, onLeave, fieldRef, atLeast = 0 }: FieldRowProps) {
  const { listening, mode } = panel
  /** The words passed the narrow field once: the face stays wide while they last. */
  const [wide, setWide] = useState(false)
  if (wide && !panel.text) setWide(false)
  const field = useRef<HTMLInputElement | null>(null)
  const ownRef = fieldRef ?? panel.fieldRef
  const setField = useCallback((el: HTMLInputElement | null) => {
    field.current = el
    ownRef(el)
  }, [ownRef])
  // Read once the row is laid out with what shares it, before a paint: words
  // wider than the narrow field take the wide face.
  const text = panel.text
  useLayoutEffect(() => {
    const el = field.current
    if (!wide && !foot && el && text && el.scrollWidth > el.clientWidth) setWide(true)
  }, [wide, foot, text, atLeast])
  // The switch shows and names what a press does: the input it switches to.
  const SwitchIcon = mode === 'typing' ? Mic : Keyboard
  const switchLabel = i18nT(mode === 'typing' ? 'components.chatInput.switch_to_voice' : 'components.chatInput.type_label')
  const width = foot ? undefined : Math.max(wide ? FIELD_FACE_WIDE : FIELD_FACE_NARROW, atLeast)
  return (
    <div
      className={`flex h-9 shrink-0 items-center gap-0.5 pr-1 ${foot ? 'pl-17' : 'pl-10'}`}
      style={width ? { width: `min(${width}px, var(--da-room-w, ${width}px))` } : undefined}
      data-testid="desktop-agent-field-row"
      data-wide={wide ? 'true' : 'false'}
      data-width={width}
    >
      <RequestField
        panel={panel}
        fieldRef={setField}
        className="h-7 min-w-0 flex-1 border-transparent bg-transparent px-1 text-[14px]"
        onLeave={onLeave}
      />
      {panel.text && (
        <SendBtn
          onClick={() => void panel.submit()}
          disabled={!panel.text.trim()}
          busy={panel.sending}
          aria-label={i18nT('desktopAgent.panel.send')}
          className="inline-flex size-7 min-h-7 shrink-0 items-center justify-center rounded-full p-0"
          {...carryAs('send')}
          data-testid="desktop-agent-send"
        >
          <ArrowUp size={15} aria-hidden="true" />
        </SendBtn>
      )}
      {onNew && <NewButton onNew={onNew} />}
      {/* The native tooltip, drawn outside the panel's small window, not the
          in-page hint, which the window's edge would cut. */}
      {listening ? (
        <span className="inline-flex h-7 min-w-7 shrink-0 items-center justify-center"><VoiceStop panel={panel} /></span>
      ) : (
        <IconButton
          aria-label={switchLabel}
          title={switchLabel}
          onClick={panel.toggleMode}
          className="inline-flex size-7 shrink-0 items-center justify-center rounded-full"
          {...carryAs('switch')}
          data-testid="desktop-agent-mode"
          data-mode={mode}
        >
          <SwitchIcon size={15} aria-hidden="true" />
        </IconButton>
      )}
    </div>
  )
}
