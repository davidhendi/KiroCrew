/**
 * The desktop agent panel's approval card (`DesktopAgentApproval`): nothing in
 * it takes the focus, Allow and the security rule's scopes take no press for
 * `ARM_MS` after the card appears, moves, changes size or comes back into
 * view, Deny always takes one, and the security rule's card is titled by what
 * the rule protects and shows the chat's own warning, compact: that it has not
 * run, the whole command once and the rule's collapsed Details, then Deny and
 * Choose how to allow, which shows the two scopes in the card's own flow.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { ApprovalCard, ApprovalNotices, CARD_ARM, type Approval } from './DesktopAgentApproval'
import { ARM_MS } from './desktopAgentIsland'
import { AWAY_ATTR } from './DesktopAgentSurface'
import type { DesktopAgentPanel } from './useDesktopAgentPanel'
import { DenyOverrideWarning, denyOverrideFamilyLine, denyOverrideSessionLabel } from '../../components/DenyOverrideDropdown'
import { i18nT } from '../../i18n/t'

const decide = vi.fn()
const setNotice = vi.fn()

function approvalOf(over: Partial<Record<string, unknown>> = {}): Approval {
  return {
    pendingApproval: { role: 'permission', content: '' },
    approvalLabel: 'Type “milk” in Notes',
    approvalSubmitting: false,
    approvalDenyRule: '',
    approvalDenyFamily: '',
    approvalDenyDetail: '',
    approvalDenyCommand: '',
    approvalNotice: null,
    approvalNoticeKind: 'status',
    handleApprovalAction: decide,
    setApprovalNotice: setNotice,
    ...over,
  } as unknown as Approval
}

function panelOf(over: Partial<{ stopping: boolean; cardsOpen: () => boolean }> = {}): DesktopAgentPanel {
  return { stopping: false, cardsOpen: () => true, ...over } as unknown as DesktopAgentPanel
}

const DENY_COMMAND = `rm -rf ~/Downloads/old-builds ${'&& rm -rf ~/Downloads/more '.repeat(12)}`.trim()
const DENY_RULE = {
  // As the chat labels a shell call: the request is the command.
  approvalLabel: `Running: ${DENY_COMMAND}`,
  approvalDenyRule: 'rm -rf .*',
  approvalDenyFamily: 'wipe',
  approvalDenyDetail: 'Blocks recursive force-deletion.',
  approvalDenyCommand: DENY_COMMAND,
}

/** How many times *words* appear in *el*'s text. */
const timesIn = (el: HTMLElement, words: string) => (el.textContent ?? '').split(words).length - 1

/** Renders the card in a holder that can carry the surface's away mark. */
function mount(approval = approvalOf(), panel = panelOf()) {
  const view = render(
    <div data-testid="holder">
      <ApprovalCard approval={approval} panel={panel} lead={<span data-testid="lead" />} />
    </div>,
  )
  return { ...view, card: () => screen.getByTestId('desktop-agent-approval') }
}

const after = (ms: number) => act(() => { vi.advanceTimersByTime(ms) })
const allow = () => screen.getByTestId('desktop-agent-allow')

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
  decide.mockReset()
  setNotice.mockReset()
})

describe('DesktopAgentApproval: the card', () => {
  it('arms for the panel\'s ARM_MS, held while the surface keeps the face out of view', () => {
    expect(ARM_MS).toBe(500)
    expect(CARD_ARM).toEqual({ ms: ARM_MS, awayAttr: AWAY_ATTR })
  })

  it('takes no focus when it comes, and an Enter then allows nothing', () => {
    mount()
    expect(document.activeElement).toBe(document.body)
    fireEvent.keyDown(document.activeElement ?? document.body, { key: 'Enter', code: 'Enter' })
    after(ARM_MS)
    fireEvent.keyDown(document.body, { key: 'Enter', code: 'Enter' })
    expect(decide).not.toHaveBeenCalled()
  })

  it('shows the request in full, the Stop in the slot, then Deny and Allow', () => {
    const { card } = mount()
    const request = screen.getByTestId('desktop-agent-approval-request')
    expect(request).toHaveTextContent('Type “milk” in Notes')
    expect(request.className).not.toMatch(/truncate|line-clamp/)
    expect(within(card()).getByTestId('lead')).toBeInTheDocument()
    expect(card()).toHaveAttribute('data-deny-override', 'false')
    expect(within(card()).getAllByRole('button').map(b => b.textContent)).toEqual(['Deny', 'Allow'])
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('spans the face, so Deny and Allow stay at its right end when a notice widens it', () => {
    const { card } = mount()
    // No width of its own: it takes the face's, at least 240 and at most the face's widest.
    expect(card()).toHaveClass('min-w-60', 'max-w-full')
    expect(card()).not.toHaveClass('w-max')
    const answers = screen.getByTestId('desktop-agent-deny').parentElement!
    expect(answers).toHaveClass('justify-end')
    expect(answers.parentElement).toBe(screen.getByTestId('desktop-agent-approval-body'))
  })

  it('Allow ignores a press for ARM_MS after the card appears, and shows that it waits', () => {
    const { card } = mount()
    expect(allow()).toHaveAttribute('aria-disabled', 'true')
    expect(allow()).not.toBeDisabled()
    expect(card()).toHaveAttribute('data-armed', 'false')
    fireEvent.click(allow())
    after(ARM_MS - 1)
    fireEvent.click(allow())
    expect(decide).not.toHaveBeenCalled()
    after(1)
    expect(allow()).not.toHaveAttribute('aria-disabled')
    expect(card()).toHaveAttribute('data-armed', 'true')
    fireEvent.click(allow())
    expect(decide).toHaveBeenCalledExactlyOnceWith('approved')
  })

  it('Deny takes a press at once', () => {
    mount()
    fireEvent.click(screen.getByTestId('desktop-agent-deny'))
    expect(decide).toHaveBeenCalledExactlyOnceWith('rejected')
  })

  it.each([
    ['moves', { left: 0, top: 24, width: 248, height: 76 }],
    ['changes size', { left: 0, top: 0, width: 300, height: 92 }],
  ])('Allow ignores a press for ARM_MS after the card %s', (_, box) => {
    const { card } = mount()
    after(ARM_MS)
    vi.spyOn(card(), 'getBoundingClientRect').mockReturnValue({ ...box, right: box.left + box.width, bottom: box.top + box.height, x: box.left, y: box.top, toJSON: () => ({}) } as DOMRect)
    act(() => { window.dispatchEvent(new Event('resize')) })
    expect(allow()).toHaveAttribute('aria-disabled', 'true')
    fireEvent.click(allow())
    after(ARM_MS - 1)
    fireEvent.click(allow())
    expect(decide).not.toHaveBeenCalled()
    after(1)
    fireEvent.click(allow())
    expect(decide).toHaveBeenCalledExactlyOnceWith('approved')
  })

  it('Allow ignores a press while the face is out of view, and for ARM_MS once it is back', async () => {
    mount()
    const holder = screen.getByTestId('holder')
    await act(async () => { holder.setAttribute(AWAY_ATTR, '') })
    after(ARM_MS * 3)
    fireEvent.click(allow())
    expect(decide).not.toHaveBeenCalled()
    await act(async () => { holder.removeAttribute(AWAY_ATTR) })
    after(ARM_MS - 1)
    fireEvent.click(allow())
    expect(decide).not.toHaveBeenCalled()
    after(1)
    fireEvent.click(allow())
    expect(decide).toHaveBeenCalledExactlyOnceWith('approved')
  })

  it('from the person\'s Stop on, both answers are disabled', () => {
    mount(approvalOf(), panelOf({ stopping: true }))
    after(ARM_MS)
    expect(allow()).toBeDisabled()
    expect(screen.getByTestId('desktop-agent-deny')).toBeDisabled()
  })

  it('a press the panel holds closed sends nothing, armed or not', () => {
    mount(approvalOf(), panelOf({ cardsOpen: () => false }))
    after(ARM_MS)
    fireEvent.click(allow())
    fireEvent.click(screen.getByTestId('desktop-agent-deny'))
    expect(decide).not.toHaveBeenCalled()
  })
})

describe('DenyOverrideWarning: the chat\'s card and the panel\'s compact one', () => {
  const props = { rule: 'rm -rf .*', family: 'wipe', detail: 'Blocks recursive force-deletion.', command: DENY_COMMAND }

  it('says what the rule protects and names the command in the chat, and leaves both to the panel\'s card when compact', () => {
    const { unmount } = render(<DenyOverrideWarning {...props} />)
    expect(screen.getByTestId('deny-override-protects')).toHaveTextContent(denyOverrideFamilyLine('wipe'))
    expect(screen.getByTestId('deny-override-command')).toHaveTextContent(i18nT('components.denyOverride.command_label'))
    expect(screen.getByRole('region')).toHaveClass('max-h-[30vh]')
    unmount()
    render(<DenyOverrideWarning {...props} compact className="pl-18" />)
    const warning = screen.getByRole('alert')
    expect(warning).toHaveClass('pl-18')
    expect(screen.queryByTestId('deny-override-protects')).toBeNull()
    expect(screen.getByTestId('deny-override-command')).not.toHaveTextContent(i18nT('components.denyOverride.command_label'))
    expect(screen.getByRole('region', { name: i18nT('components.denyOverride.command_label') })).toHaveClass('max-h-24')
    // The rest is the same in both: that it has not run, and the Details.
    expect(warning).toHaveTextContent(i18nT('components.denyOverride.not_run'))
    expect(screen.getByTestId('deny-override-details')).toHaveTextContent(i18nT('components.denyOverride.rule_label', { rule: props.rule }))
  })
})

describe('DesktopAgentApproval: a security rule', () => {
  it('is the 340 pt card titled by what the rule protects, then the chat\'s warning that it has not run, as an alert', () => {
    const { card } = mount(approvalOf(DENY_RULE))
    expect(card()).toHaveAttribute('data-deny-override', 'true')
    expect(card()).toHaveClass('w-85')
    const title = screen.getByTestId('desktop-agent-approval-request')
    expect(title).toHaveTextContent(denyOverrideFamilyLine('wipe'))
    expect(title).toHaveClass('text-warn-text')
    const warning = screen.getByRole('alert')
    expect(warning).toBe(screen.getByTestId('deny-override-warning'))
    expect(warning).toHaveTextContent(i18nT('components.denyOverride.not_run'))
    // The family line once, in the title: the warning does not say it again.
    expect(within(warning).queryByTestId('deny-override-protects')).toBeNull()
    expect(timesIn(card(), denyOverrideFamilyLine('wipe'))).toBe(1)
  })

  it('shows the command once only, in its box: the title does not repeat it', () => {
    const { card } = mount(approvalOf(DENY_RULE))
    expect(screen.getByTestId('desktop-agent-approval-request')).not.toHaveTextContent(DENY_COMMAND)
    expect(timesIn(card(), DENY_COMMAND)).toBe(1)
    expect(within(screen.getByTestId('deny-override-command')).getByRole('region')).toHaveTextContent(DENY_COMMAND)
    // Its name is the region's, not a second visible line.
    expect(timesIn(card(), i18nT('components.denyOverride.command_label'))).toBe(0)
  })

  it('shows the whole command in a named region that scrolls past 96 pt, never cut', () => {
    mount(approvalOf(DENY_RULE))
    const command = screen.getByRole('region', { name: i18nT('components.denyOverride.command_label') })
    expect(command).toHaveTextContent(DENY_COMMAND)
    expect(command).toHaveClass('max-h-24', 'overflow-y-auto', 'whitespace-pre-wrap', 'break-all', 'font-mono')
    expect(command.className).not.toMatch(/truncate|line-clamp|overflow-hidden/)
    expect(command).toHaveAttribute('tabindex', '0')
  })

  it('keeps the rule\'s Details after the command, collapsed: its description and its id', () => {
    mount(approvalOf(DENY_RULE))
    const details = screen.getByTestId('deny-override-details')
    expect(details.tagName).toBe('DETAILS')
    expect(details).not.toHaveAttribute('open')
    expect(details.querySelector('summary')).toHaveTextContent(i18nT('components.denyOverride.details'))
    expect(within(details).getByTestId('deny-override-detail')).toHaveTextContent(DENY_RULE.approvalDenyDetail)
    expect(details).toHaveTextContent(i18nT('components.denyOverride.rule_label', { rule: DENY_RULE.approvalDenyRule }))
    const command = screen.getByTestId('deny-override-command')
    expect(command.compareDocumentPosition(details) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })

  it('has two controls in its row, Deny and Choose how to allow, which only shows the scopes, in the card under the command', () => {
    const { card } = mount(approvalOf(DENY_RULE))
    expect(screen.queryByTestId('desktop-agent-allow')).toBeNull()
    const buttons = within(card()).getAllByRole('button')
    expect(buttons.map(b => b.getAttribute('data-testid'))).toEqual(['desktop-agent-deny', 'deny-override-trigger'])
    const trigger = buttons[1]
    expect(trigger).not.toHaveAttribute('aria-haspopup')
    expect(trigger).toHaveAttribute('aria-expanded', 'false')
    expect(trigger).toHaveTextContent(i18nT('components.denyOverride.override'))
    expect(buttons[0].parentElement).toBe(trigger.parentElement)
    after(ARM_MS)
    fireEvent.click(trigger)
    expect(decide).not.toHaveBeenCalled()
    expect(trigger).toHaveAttribute('aria-expanded', 'true')
    const scopes = screen.getByTestId('deny-override-scopes')
    expect(trigger).toHaveAttribute('aria-controls', scopes.id)
    // In the card's own flow after the command, never a menu over it.
    expect(card().contains(scopes)).toBe(true)
    expect(screen.queryByRole('menu')).toBeNull()
    expect(screen.getByTestId('deny-override-command').compareDocumentPosition(scopes) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
    // Each scope in full: the session's says how far it reaches, and wraps.
    const rows = within(scopes).getAllByRole('button')
    expect(rows.map(row => row.textContent)).toEqual([i18nT('components.denyOverride.allow_once'), denyOverrideSessionLabel('wipe')])
    for (const row of rows) {
      expect(row).toHaveClass('w-full', 'break-words')
      expect(row.className).not.toMatch(/truncate|line-clamp|whitespace-nowrap|overflow-hidden/)
    }
    fireEvent.click(trigger)
    expect(screen.queryByTestId('deny-override-scopes')).toBeNull()
    expect(decide).not.toHaveBeenCalled()
  })

  it.each([
    ['Allow once', 'deny_override_once'],
    ['Allow for this session', 'deny_override_session'],
  ])('%s takes no press for ARM_MS once the scopes grow the card, then sends its decision', (label, action) => {
    const { card } = mount(approvalOf(DENY_RULE))
    after(ARM_MS)
    // The scopes make the card taller, as they do in the panel.
    vi.spyOn(card(), 'getBoundingClientRect').mockImplementation(() => {
      const height = screen.queryByTestId('deny-override-scopes') ? 260 : 180
      return { left: 0, top: 0, width: 340, height, right: 340, bottom: height, x: 0, y: 0, toJSON: () => ({}) } as DOMRect
    })
    fireEvent.click(screen.getByTestId('deny-override-trigger'))
    const row = () => within(screen.getByTestId('deny-override-scopes')).getAllByRole('button').find(r => r.textContent?.startsWith(label))!
    expect(row()).toHaveAttribute('aria-disabled', 'true')
    fireEvent.click(row())
    after(ARM_MS - 1)
    fireEvent.click(row())
    expect(decide).not.toHaveBeenCalled()
    after(1)
    expect(row()).not.toHaveAttribute('aria-disabled')
    fireEvent.click(row())
    expect(decide).toHaveBeenCalledExactlyOnceWith(action)
  })

  it('Deny takes a press at once, and the Stop disables both controls', () => {
    const { unmount } = mount(approvalOf(DENY_RULE))
    fireEvent.click(screen.getByTestId('desktop-agent-deny'))
    expect(decide).toHaveBeenCalledExactlyOnceWith('rejected')
    unmount()
    mount(approvalOf(DENY_RULE), panelOf({ stopping: true }))
    for (const id of ['desktop-agent-deny', 'deny-override-trigger']) expect(screen.getByTestId(id)).toBeDisabled()
  })
})

describe('DesktopAgentApproval: the notices', () => {
  it('a decision that did not land is an error with no hand-off, dismissed by its own button', () => {
    render(<ApprovalNotices approval={approvalOf({ approvalNoticeKind: 'error', approvalNotice: 'Could not submit that decision.' })} />)
    const notice = screen.getByTestId('desktop-agent-approval-error')
    expect(notice).toHaveTextContent('Could not submit that decision.')
    expect(notice).not.toHaveTextContent(i18nT('components.askAgent.ask_the_agent'))
    fireEvent.click(within(notice).getByRole('button', { name: i18nT('components.errorNotice.dismiss') }))
    expect(setNotice).toHaveBeenCalledWith(null)
  })

  it('a settled decision is a status, and nothing shows without a notice', () => {
    const { rerender, container } = render(<ApprovalNotices approval={approvalOf({ approvalNoticeKind: 'settled', approvalNotice: 'Allowed' })} />)
    expect(screen.getByRole('status')).toHaveTextContent('Allowed')
    rerender(<ApprovalNotices approval={approvalOf()} />)
    expect(container.textContent).toBe('')
  })

  it('draws no box without a notice, so the one around it stays empty and holds no width on the face', () => {
    const { container, rerender } = render(<div data-testid="below"><ApprovalNotices approval={approvalOf()} /></div>)
    expect(screen.getByTestId('below')).toBeEmptyDOMElement()
    // An error the panel has no words for shows nothing either.
    rerender(<div data-testid="below"><ApprovalNotices approval={approvalOf({ approvalNoticeKind: 'error', approvalNotice: <b>no words</b> })} /></div>)
    expect(screen.getByTestId('below')).toBeEmptyDOMElement()
    expect(container.querySelector('[data-testid="below"]')?.matches(':empty')).toBe(true)
  })
})
