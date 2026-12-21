/**
 * The approval a run's step waits on, as the desktop agent's panel shows it:
 * its own card face, grown out of the orb, answered here as in any chat.
 *
 * - An ordinary approval: the run's Stop in the slot, the request in full
 *   (never cut), then Deny and Allow at the second row's right end. 248 pt
 *   wide, growing to 340 for a longer request. It spans the face, so a notice
 *   under it that widens the face keeps Deny and Allow at the face's right
 *   end.
 * - An approval that would override a security rule: the 340 pt card. Its
 *   title is the rule family's line, so the command shows once, in its box.
 *   Under it the chat's own warning, compact (`DenyOverrideWarning`,
 *   `role=alert`): `It has not run.`, the command in mono, capped at 96 pt
 *   with its own scroll and never cut, and the rule's collapsed Details (its
 *   description and id), then Deny and Choose how to allow (`OverrideScopes`). That control only shows the two
 *   scopes, in the card's own flow under it, so the panel grows to hold them:
 *   nothing covers the command, and each scope reads in full. The refused
 *   command runs only from a scope picked there, one deliberate step away.
 *
 * The head row (Stop and the request) stays where it is: a card taller than
 * the room scrolls only its body under it, so Stop is always in view.
 *
 * Nothing in the card takes the focus when it comes, so a stray Enter allows
 * nothing. Allow and the two scopes take no press for `ARM_MS` after the
 * card appears, moves or changes size (`usePressArm`), so the scopes wait out
 * the time again once they show; Deny and Choose how to allow always take
 * one. From the person's Stop on, the card is locked
 * (`DesktopAgentPanel.cardsOpen`): the Stop refuses it at the gateway, and an
 * Allow sent before that lands would let the run act.
 */
import { useEffect, useId, useRef, useState, type ReactNode } from 'react'
import { CheckCircle, ChevronDown, Clock, ShieldAlert } from 'lucide-react'
import { Btn } from '../../components/ui'
import ErrorNotice from '../../components/ErrorNotice'
import { DenyOverrideWarning, denyOverrideFamilyLine, denyOverrideSessionLabel, type DenyOverrideAction } from '../../components/DenyOverrideDropdown'
import { approvalBtnClass, type useToolApproval } from '../../components/chat-input/approval'
import { cn } from '../../lib/utils'
import { ArmFade, usePressArm, type PressArm, type PressArmOptions } from '../../components/pressArm'
import { CARD_BUTTON, CARD_BUTTON_SM, CARD_BUTTON_TONE, CARD_FOCUS } from '../../components/compactCard'
import { i18nT } from '../../i18n/t'
import { ARM_MS } from './desktopAgentIsland'
import { AWAY_ATTR } from './DesktopAgentSurface'
import type { DesktopAgentPanel } from './useDesktopAgentPanel'

export type Approval = ReturnType<typeof useToolApproval>

/** How every card in the panel arms: `ARM_MS`, held while the surface keeps
 *  the face out of view. */
export const CARD_ARM: PressArmOptions = { ms: ARM_MS, awayAttr: AWAY_ATTR }

/** The card's title, which the page also says as the card comes: the request,
 *  or for a security rule's card what the rule protects, since its request is
 *  the command, which the card shows once, in its box. */
export function approvalTitle(approval: Approval): string {
  return approval.approvalDenyRule ? denyOverrideFamilyLine(approval.approvalDenyFamily) : approval.approvalLabel
}

/** A scope's look: a full-width row whose words wrap, so a long scope reads
 *  in full in the card's width. */
const SCOPE = 'w-full items-start justify-start gap-1.5 rounded-lg px-2.5 py-1 text-left text-[12px] leading-4 font-medium break-words'

interface OverrideScopesProps {
  arm: PressArm
  family?: string
  locked: boolean
  /** The scopes show. The card holds it, so showing them renders the card
   *  and its arm sees the new size. */
  open: boolean
  onOpen: (open: boolean) => void
  /** Sends a scope's decision, once the arm takes a press. */
  onPick: (action: DenyOverrideAction) => void
  /** Deny, the row's first control. */
  deny: ReactNode
}

/** Deny and Choose how to allow, then the two scopes it shows: Allow once
 *  first, the narrower grant, then Allow for this session, named for the
 *  rule's family. In flow, not a menu over the card. */
function OverrideScopes({ arm, family, locked, open, onOpen, onPick, deny }: OverrideScopesProps) {
  const list = useId()
  const box = useRef<HTMLDivElement>(null)
  // A card taller than the room scrolls its body: the scopes come into view.
  useEffect(() => { if (open) box.current?.scrollIntoView?.({ block: 'nearest' }) }, [open])
  const waiting = !arm.armed
  const scope = (action: DenyOverrideAction, Icon: typeof Clock, words: string, testId: string) => (
    <Btn type="button" onClick={() => onPick(action)} disabled={locked} aria-disabled={waiting || undefined} className={cn(SCOPE, CARD_BUTTON_TONE)} data-testid={testId}>
      <Icon size={12} className="mt-0.5 shrink-0 text-warn" aria-hidden="true" />
      <span className="min-w-0">{words}</span>
    </Btn>
  )
  return (
    <>
      <div className="flex flex-wrap justify-end gap-1.5 pt-1 pr-2 pb-2 pl-3">
        {deny}
        <Btn
          type="button"
          onClick={() => onOpen(!open)}
          disabled={locked}
          aria-expanded={open}
          aria-controls={list}
          className={cn(approvalBtnClass, CARD_BUTTON_SM, CARD_BUTTON_TONE)}
          data-testid="deny-override-trigger"
        >
          <ShieldAlert size={12} className="shrink-0 text-warn" aria-hidden="true" />
          {i18nT('components.denyOverride.override')}
          <ChevronDown size={12} className={`shrink-0 ${open ? 'rotate-180' : ''}`} aria-hidden="true" />
        </Btn>
      </div>
      {open && (
        <div ref={box} id={list} role="group" aria-label={i18nT('components.denyOverride.override')} className="pr-2.5 pb-2 pl-18" data-testid="deny-override-scopes">
          <ArmFade arm={arm} className="w-full flex-col gap-1">
            {scope('deny_override_once', CheckCircle, i18nT('components.denyOverride.allow_once'), 'deny-override-once')}
            {scope('deny_override_session', Clock, denyOverrideSessionLabel(family), 'deny-override-session')}
          </ArmFade>
        </div>
      )}
    </>
  )
}

export interface ApprovalCardProps {
  approval: Approval
  panel: DesktopAgentPanel
  /** The head row's first control, in the slot: the run's Stop. */
  lead?: ReactNode
}

/** The card for `approval.pendingApproval`. Keyed by its request
 *  (`approval.approvalKey`), so a new request arms again. */
export function ApprovalCard({ approval, panel, lead }: ApprovalCardProps) {
  const arm = usePressArm(CARD_ARM)
  const [scopes, setScopes] = useState(false)
  const { approvalDenyRule: denyRule, approvalDenyFamily: family, approvalDenyCommand: command, approvalDenyDetail: detail } = approval
  const locked = approval.approvalSubmitting || panel.stopping
  const waiting = !arm.armed
  const decide = (action: string) => { if (panel.cardsOpen()) approval.handleApprovalAction(action) }
  const commit = (action: string) => { if (arm.ready()) decide(action) }
  const answer = denyRule ? CARD_BUTTON_SM : CARD_BUTTON
  const denyButton = (
    <Btn type="button" onClick={() => decide('rejected')} disabled={locked} className={`${answer} ${CARD_BUTTON_TONE}`} {...CARD_FOCUS} data-testid="desktop-agent-deny">
      {i18nT('desktopAgent.panel.deny')}
    </Btn>
  )
  return (
    <div
      ref={arm.ref}
      className={`flex min-h-0 flex-col ${denyRule ? 'w-85 max-w-full' : 'max-w-full min-w-60'}`}
      data-testid="desktop-agent-approval"
      data-deny-override={denyRule ? 'true' : 'false'}
      data-armed={arm.armed ? 'true' : 'false'}
    >
      <div className="flex min-h-9 shrink-0 items-start gap-2 pr-2 pl-10" data-testid="desktop-agent-approval-head">
        <span className="mt-1.5 inline-flex h-6 min-w-6 shrink-0 items-center justify-center">{lead}</span>
        <p className={`min-w-0 flex-1 pt-2.25 text-[13px] leading-4.5 font-medium break-words ${denyRule ? 'text-warn-text' : 'text-text-strong'}`} data-testid="desktop-agent-approval-request">
          {approvalTitle(approval)}
        </p>
      </div>
      <div className="min-h-0 overflow-y-auto" data-testid="desktop-agent-approval-body">
        {denyRule && <DenyOverrideWarning compact rule={denyRule} family={family} detail={detail} command={command} className="pt-0.5 pr-2.5 pb-1.5 pl-18 leading-4" />}
        {denyRule ? (
          <OverrideScopes arm={arm} family={family} locked={locked} open={scopes} onOpen={setScopes} onPick={commit} deny={denyButton} />
        ) : (
          <div className="flex flex-wrap justify-end gap-1.5 pt-1 pr-2 pb-2 pl-18">
            {denyButton}
            <ArmFade arm={arm} className="gap-1.5">
              <Btn primary type="button" onClick={() => commit('approved')} disabled={locked} aria-disabled={waiting || undefined} className={answer} data-testid="desktop-agent-allow">
                {i18nT('desktopAgent.panel.allow')}
              </Btn>
            </ArmFade>
          </div>
        )}
      </div>
    </div>
  )
}

/** Why the last answer did not land, or what it did: under the card while it
 *  waits, and on the run's face once it is gone. Nothing at all without a
 *  notice, so the box around it stays empty and holds no width on the face. */
export function ApprovalNotices({ approval }: { approval: Approval }) {
  const { approvalNotice: notice, approvalNoticeKind: noticeKind } = approval
  const failed = noticeKind === 'error' && typeof notice === 'string' && notice ? notice : null
  const settled = noticeKind !== 'error' && notice ? notice : null
  if (!failed && !settled) return null
  return (
    // No hand-off: the request field's unsent words (`panel.text`); the hand-off
    // would load the chat page over this window. The card stays pending for
    // another try.
    <div className="shrink-0 pr-3 pb-2 pl-18">
      <ErrorNotice variant="inline" message={failed} onDismiss={() => approval.setApprovalNotice(null)} testId="desktop-agent-approval-error" />
      {settled && <div className="text-[12px] text-muted" role="status" data-testid="desktop-agent-approval-status">{settled}</div>}
    </div>
  )
}
