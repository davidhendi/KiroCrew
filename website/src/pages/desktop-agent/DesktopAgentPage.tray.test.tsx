/**
 * The menu bar item's face as the desktop agent panel's page reports it.
 * Every state report carries the face the page rules in the same render
 * (`orbRuling.ts` `trayFace`): `rest` while a run is live, a card included,
 * since the panel shows those; `done` and `notdone` while an ending is
 * unread, even after its face is gone, else `rest`.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import { bridge, endDesktopAgentPageCase, mount, ready, reply, resetDesktopAgentPageCase, shortcut, SLOT, state, tool, viewIs } from '../../test/desktopAgentPageSetup'
import { appendSlotMessage, resolveNativeApprovalRows, setQuestionCard } from '../../store/chatSlice'
import { DESKTOP_AGENT_STATE_QUERY_KEY } from '../../api/desktopAgentStateQuery'
import { INPUT_MODE_STORAGE_KEY } from './useDesktopAgentPanel'

const CARD = { role: 'permission', content: 'Click in Notes', cls: 'msg msg-p', meta: { approval_id: 'ap-1', tool_call_id: 'call-1' } }
const QUESTIONS = [{ question: 'Which note?', options: [{ label: 'Groceries' }, { label: 'Work' }] }]
const DONE = { ...state('idle'), run: { state: 'idle' as const, reason: 'done', target_app: '' } }

/** The face the newest state report carried. */
const lastFace = () => (bridge.reportState.mock.calls.at(-1)?.[0] as { tray?: string } | undefined)?.tray
const faceIs = (tray: string) => waitFor(() => expect(lastFace()).toBe(tray))

beforeEach(() => {
  resetDesktopAgentPageCase()
  localStorage.setItem(INPUT_MODE_STORAGE_KEY, 'typing')
})

afterEach(() => {
  endDesktopAgentPageCase()
})

describe('desktop agent panel: the menu bar item\'s face', () => {
  it('is rest with nothing on screen, and rest while a run is live, paused included: the panel shows the run', async () => {
    const view = mount(state('idle'))
    await ready()
    await faceIs('rest')
    act(() => { view.queryClient.setQueryData(DESKTOP_AGENT_STATE_QUERY_KEY, state('running')) })
    await waitFor(() => expect(bridge.reportState).toHaveBeenLastCalledWith({ live: true, listening: false, tray: 'rest' }))
    act(() => { view.queryClient.setQueryData(DESKTOP_AGENT_STATE_QUERY_KEY, state('paused')) })
    await waitFor(() => expect(bridge.reportState).toHaveBeenLastCalledWith({ live: true, listening: false, tray: 'rest' }))
  })

  it('stays rest while a card waits and once it is answered: the card is on screen', async () => {
    const view = mount(state('running'))
    await faceIs('rest')
    act(() => { view.store.dispatch(appendSlotMessage({ slot: SLOT, message: CARD })) })
    await screen.findByTestId('desktop-agent-approval')
    expect(lastFace()).toBe('rest')
    act(() => { view.store.dispatch(resolveNativeApprovalRows({ id: 'ap-1', slot: SLOT, decision: 'approved' })) })
    await waitFor(() => expect(screen.queryByTestId('desktop-agent-approval')).toBeNull())
    expect(lastFace()).toBe('rest')
    act(() => { view.store.dispatch(setQuestionCard({ slot: SLOT, ask_id: 'ask-1', questions: QUESTIONS })) })
    await screen.findByTestId('compact-question-card')
    expect(lastFace()).toBe('rest')
  })

  it('keeps done after the ending\'s face is gone unseen, until a summons', async () => {
    const view = mount(state('running'))
    await viewIs('mark')
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
    try {
      act(() => {
        view.store.dispatch(appendSlotMessage({ slot: SLOT, message: tool('call-1', { done: true }) }))
        view.store.dispatch(appendSlotMessage({ slot: SLOT, message: reply('It is 4.') }))
        view.queryClient.setQueryData(DESKTOP_AGENT_STATE_QUERY_KEY, DONE)
      })
      expect(lastFace()).toBe('done')
      act(() => { vi.advanceTimersByTime(8_000) })
      act(() => { vi.advanceTimersByTime(300) })
      expect(bridge.hidePanel).toHaveBeenCalledTimes(1)
      expect(screen.getByTestId('desktop-agent-panel')).toHaveAttribute('data-view', 'pill')
      expect(lastFace()).toBe('done')
    } finally {
      vi.useRealTimers()
    }
    act(() => shortcut())
    await faceIs('rest')
  })

  it('is notdone while a not done ending is unread, and rest once the run is opened', async () => {
    const view = mount(state('running'))
    await viewIs('mark')
    act(() => {
      view.store.dispatch(appendSlotMessage({ slot: SLOT, message: tool('call-1', { done: true }) }))
      view.store.dispatch(appendSlotMessage({ slot: SLOT, message: { role: 'tool', content: 'Refused: computer_click', cls: 'msg msg-t', meta: { tool_call_id: 'call-1' } } as never }))
      view.queryClient.setQueryData(DESKTOP_AGENT_STATE_QUERY_KEY, DONE)
    })
    await faceIs('notdone')
    fireEvent.click(screen.getByTestId('desktop-agent-mark'))
    await viewIs('island')
    await faceIs('rest')
  })
})
