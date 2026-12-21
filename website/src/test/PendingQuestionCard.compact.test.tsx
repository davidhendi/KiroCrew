/**
 * The compact `ask_question` card (`PendingQuestionCard compact`), as the
 * desktop agent's panel shows it: the header as a prefix, pill choices (boxes
 * for `multiSelect`), one answer row, pages in the head, `{n} still
 * unanswered` on the last page, the count only near the limit, and no help
 * line on screen. Submit, Next and Enter in the answer take no press while the
 * card's arm runs; nothing takes the focus when it comes. Without the prop the
 * chat's card is drawn, and the chat's own cases stay in
 * `PendingQuestionCard.test.tsx`.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { Provider } from 'react-redux'

// The raised-by label reads the Shared Crew decisions; this file is about the card itself.
vi.mock('../pages/chat/shared-crew/useRaisedBy', () => ({ useRaisedBy: () => '' }))
import PendingQuestionCard from '../components/PendingQuestionCard'
import { createTestStore } from './helpers'
import { api, ApiError } from '../api/client'
import { ASK_MAX_ANSWER_LEN } from '../utils/askQuestionTool'
import { i18nT } from '../i18n/t'

type Q = { question: string; header?: string; options: { label: string; description?: string }[]; multiSelect?: boolean }

const ONE: Q[] = [{ question: 'Which note should I add it to?', header: 'Note', options: [{ label: 'Groceries' }, { label: 'Weekend list', description: 'Shared with the family' }] }]
const MANY: Q[] = [{ question: 'Which lists?', options: [{ label: 'Groceries' }, { label: 'Weekend' }, { label: 'Work' }], multiSelect: true }]
const PAGES: Q[] = [
  { question: 'Which note?', options: [{ label: 'Groceries' }, { label: 'Work' }] },
  { question: 'Which folder?', options: [{ label: 'Home' }, { label: 'Office' }] },
]
const ARM = { ms: 500 }

const storeWith = (questions: Q[], askId: string | null = 'ask-1') =>
  createTestStore({
    chat: {
      activeSlot: 'chat-1',
      messages: [],
      pendingQuestions: { 'chat-1': { slot: 'chat-1', ...(askId ? { ask_id: askId } : { serverCardId: 'card-1' }), questions } },
    },
  } as never)

function mount(questions: Q[], { askId = 'ask-1' as string | null, compact = true, locked = false } = {}) {
  const store = storeWith(questions, askId)
  const onFallbackSend = vi.fn()
  const onDirectSend = vi.fn()
  render(
    <Provider store={store}>
      <PendingQuestionCard slotKey="chat-1" onFallbackSend={onFallbackSend} onDirectSend={onDirectSend} compact={compact} locked={locked} lead={<span data-testid="lead" />} arm={ARM} />
    </Provider>,
  )
  return { store, onFallbackSend, onDirectSend }
}

const card = () => screen.getByTestId('compact-question-card')
const choice = (label: string) => within(screen.getByTestId('compact-question-choices')).getByRole('button', { name: label })
const submit = () => screen.getByTestId('compact-question-submit')
const answerBox = () => screen.getByRole('textbox', { name: i18nT('components.questionCard.custom_answer') })
const after = (ms: number) => act(() => { vi.advanceTimersByTime(ms) })

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] })
})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('PendingQuestionCard compact: one question', () => {
  it('draws the head row, the pills and one answer row, with nothing focused', () => {
    mount(ONE)
    expect(document.activeElement).toBe(document.body)
    expect(within(card()).getByTestId('lead')).toBeInTheDocument()
    // The agent's header is content: a quiet uppercase prefix before the question.
    const header = screen.getByTestId('compact-question-header')
    expect(header).toHaveTextContent('Note')
    expect(header).toHaveClass('uppercase', 'text-muted', 'text-[11px]')
    expect(header.parentElement).toHaveTextContent('NoteWhich note should I add it to?')
    // The choices group is named by the question.
    expect(screen.getByRole('group', { name: 'Which note should I add it to?' })).toBe(screen.getByTestId('compact-question-choices'))
    expect(choice('Groceries')).toHaveAttribute('aria-pressed', 'false')
    expect(choice('Groceries')).toHaveClass('rounded-full')
    // A choice's description is its tooltip.
    expect(choice('Weekend list')).toHaveAttribute('title', 'Shared with the family')
    expect(answerBox()).toHaveAttribute('placeholder', i18nT('components.questionCard.custom_answer'))
    const dismiss = screen.getByRole('button', { name: i18nT('components.questionCard.dismiss_question_without_answering') })
    expect(dismiss).toHaveTextContent(/^Dismiss$/)
    expect(submit()).toBeDisabled()
    // No pager on one question.
    expect(screen.queryByRole('button', { name: i18nT('components.questionCard.next_question') })).toBeNull()
  })

  it('says what Dismiss does in a line on screen, as the chat card does; the selection rule is for assistive technology only', () => {
    mount(ONE)
    expect(screen.getByText(i18nT('components.questionCard.select_one_rule'))).toHaveClass('sr-only')
    const hint = screen.getByTestId('compact-question-dismiss-hint')
    expect(hint).toHaveTextContent(i18nT('components.questionCard.dismiss_hint_short'))
    expect(hint).not.toHaveClass('sr-only')
    expect(screen.getByRole('button', { name: i18nT('components.questionCard.dismiss_question_without_answering') })).toHaveAccessibleDescription(i18nT('components.questionCard.dismiss_hint_short'))
    expect(screen.queryByPlaceholderText(i18nT('components.questionCard.or_type_a_custom_answer'))).toBeNull()
  })

  it('a pick puts a check on its pill and enables Submit', () => {
    mount(ONE)
    fireEvent.click(choice('Groceries'))
    expect(choice('Groceries')).toHaveAttribute('aria-pressed', 'true')
    expect(choice('Groceries').querySelector('svg')).not.toBeNull()
    expect(choice('Weekend list').querySelector('svg')).toBeNull()
    expect(submit()).not.toBeDisabled()
  })

  it('Submit ignores a press while the arm runs, then answers through the wait', async () => {
    const answer = vi.spyOn(api, 'answerQuestion').mockResolvedValue({ ok: true } as never)
    const { store } = mount(ONE)
    fireEvent.click(choice('Groceries'))
    expect(submit()).toHaveAttribute('aria-disabled', 'true')
    fireEvent.click(submit())
    after(ARM.ms - 1)
    fireEvent.click(submit())
    expect(answer).not.toHaveBeenCalled()
    after(1)
    expect(submit()).not.toHaveAttribute('aria-disabled')
    fireEvent.click(submit())
    expect(answer).toHaveBeenCalledExactlyOnceWith('ask-1', { 'Which note should I add it to?': 'Groceries' })
    vi.useRealTimers()
    await waitFor(() => expect(store.getState().chat.pendingQuestions?.['chat-1']).toBeUndefined())
  })

  it('Enter in the custom answer ignores the key while the arm runs, then submits', async () => {
    const answer = vi.spyOn(api, 'answerQuestion').mockResolvedValue({ ok: true } as never)
    mount(ONE)
    fireEvent.change(answerBox(), { target: { value: 'The shared one' } })
    fireEvent.keyDown(answerBox(), { key: 'Enter', code: 'Enter' })
    expect(answer).not.toHaveBeenCalled()
    after(ARM.ms)
    fireEvent.keyDown(answerBox(), { key: 'Enter', code: 'Enter' })
    expect(answer).toHaveBeenCalledExactlyOnceWith('ask-1', { 'Which note should I add it to?': 'The shared one' })
    await act(async () => {})
  })

  it('Dismiss takes a press at once', async () => {
    const answer = vi.spyOn(api, 'answerQuestion').mockResolvedValue({ ok: true } as never)
    mount(ONE)
    fireEvent.click(screen.getByTestId('compact-question-dismiss'))
    expect(answer).toHaveBeenCalledExactlyOnceWith('ask-1', undefined)
    await act(async () => {})
  })

  it('a host that holds the card closed disables Submit and Dismiss', () => {
    mount(ONE, { locked: true })
    fireEvent.click(choice('Groceries'))
    after(ARM.ms)
    expect(submit()).toBeDisabled()
    expect(screen.getByTestId('compact-question-dismiss')).toBeDisabled()
  })

  it('a failed answer says so under the card, at the words column', async () => {
    vi.spyOn(api, 'answerQuestion').mockRejectedValue(new ApiError(500, 'down'))
    mount(ONE)
    fireEvent.click(choice('Groceries'))
    after(ARM.ms)
    fireEvent.click(submit())
    vi.useRealTimers()
    const error = await screen.findByTestId('pending-question-error')
    expect(error.parentElement).toHaveClass('pl-18')
    expect(card().compareDocumentPosition(error) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  })
})

describe('PendingQuestionCard compact: several answers', () => {
  it('the pills carry boxes and any number can be on', async () => {
    const answer = vi.spyOn(api, 'answerQuestion').mockResolvedValue({ ok: true } as never)
    mount(MANY)
    expect(screen.getByText(i18nT('components.questionCard.select_many_rule'))).toHaveClass('sr-only')
    for (const label of ['Groceries', 'Weekend', 'Work']) {
      const box = choice(label).querySelector('[aria-hidden="true"]')
      expect(box).toHaveClass('size-3', 'rounded-[3px]')
    }
    fireEvent.click(choice('Groceries'))
    fireEvent.click(choice('Work'))
    expect(choice('Groceries')).toHaveAttribute('aria-pressed', 'true')
    expect(choice('Work')).toHaveAttribute('aria-pressed', 'true')
    expect(choice('Weekend')).toHaveAttribute('aria-pressed', 'false')
    expect(choice('Work').querySelector('[aria-hidden="true"]')).toHaveClass('bg-accent')
    after(ARM.ms)
    fireEvent.click(submit())
    expect(answer).toHaveBeenCalledExactlyOnceWith('ask-1', { 'Which lists?': 'Groceries, Work' })
    await act(async () => {})
  })
})

describe('PendingQuestionCard compact: pages', () => {
  it('puts the page in the head between Previous question and Next question', () => {
    mount(PAGES)
    const previous = screen.getByRole('button', { name: i18nT('components.questionCard.previous_question') })
    const next = screen.getByRole('button', { name: i18nT('components.questionCard.next_question') })
    expect(previous).toBeDisabled()
    expect(next).not.toBeDisabled()
    expect(previous.parentElement).toHaveTextContent('1/2')
    expect(screen.getByText(i18nT('components.questionCard.question_x_of_y', { current: 1, total: 2 }))).toHaveClass('sr-only')
    fireEvent.click(next)
    expect(screen.getByText('Which folder?')).toBeInTheDocument()
    expect(previous.parentElement).toHaveTextContent('2/2')
  })

  it('Next takes Submit\'s place until the last page, and ignores a press while the arm runs', () => {
    mount(PAGES)
    expect(screen.queryByTestId('compact-question-submit')).toBeNull()
    const next = screen.getByTestId('compact-question-next')
    expect(next).toBeDisabled()
    // A pick with a later question unanswered moves on by itself, as in the chat.
    fireEvent.click(choice('Groceries'))
    expect(screen.getByText('Which folder?')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: i18nT('components.questionCard.previous_question') }))
    const again = screen.getByTestId('compact-question-next')
    expect(again).not.toBeDisabled()
    expect(again).toHaveAttribute('aria-disabled', 'true')
    fireEvent.click(again)
    expect(screen.getByText('Which note?')).toBeInTheDocument()
    after(ARM.ms)
    fireEvent.click(screen.getByTestId('compact-question-next'))
    expect(screen.getByText('Which folder?')).toBeInTheDocument()
  })

  it('on the last page, says how many are still unanswered under the answer row, and Submits once all are', async () => {
    const answer = vi.spyOn(api, 'answerQuestion').mockResolvedValue({ ok: true } as never)
    mount(PAGES)
    expect(screen.queryByTestId('compact-question-unanswered')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: i18nT('components.questionCard.next_question') }))
    expect(screen.getByTestId('compact-question-unanswered')).toHaveTextContent(i18nT('components.questionCard.n_still_unanswered', { count: 2 }))
    // The pick moves on to the question still unanswered, as in the chat.
    fireEvent.click(choice('Office'))
    expect(screen.getByText('Which note?')).toBeInTheDocument()
    fireEvent.click(choice('Work'))
    fireEvent.click(screen.getByRole('button', { name: i18nT('components.questionCard.next_question') }))
    expect(screen.getByText('Which folder?')).toBeInTheDocument()
    expect(screen.queryByTestId('compact-question-unanswered')).toBeNull()
    after(ARM.ms)
    fireEvent.click(submit())
    expect(answer).toHaveBeenCalledExactlyOnceWith('ask-1', { 'Which note?': 'Work', 'Which folder?': 'Office' })
    await act(async () => {})
  })
})

describe('PendingQuestionCard compact: the answer\'s limit', () => {
  it('counts what is left only in the last 20 characters, and says when a paste is cut', () => {
    mount(ONE)
    const count = screen.getByTestId('custom-answer-chars-left')
    expect(count).toHaveAttribute('aria-live', 'polite')
    fireEvent.change(answerBox(), { target: { value: 'x'.repeat(ASK_MAX_ANSWER_LEN - 21) } })
    expect(count).toBeEmptyDOMElement()
    fireEvent.change(answerBox(), { target: { value: 'x'.repeat(ASK_MAX_ANSWER_LEN - 20) } })
    expect(count).toHaveTextContent(i18nT('components.questionCard.chars_left', { count: 20 }))
    fireEvent.change(answerBox(), { target: { value: 'x'.repeat(ASK_MAX_ANSWER_LEN) } })
    expect(count).toHaveTextContent(i18nT('components.questionCard.answer_at_limit', { count: ASK_MAX_ANSWER_LEN }))
    expect(answerBox()).toHaveAttribute('maxLength', String(ASK_MAX_ANSWER_LEN))
  })
})

describe('PendingQuestionCard without compact', () => {
  it('draws the chat\'s card, help line and placeholder included', () => {
    mount(ONE, { compact: false })
    expect(screen.queryByTestId('compact-question-card')).toBeNull()
    expect(screen.getByPlaceholderText(i18nT('components.questionCard.or_type_a_custom_answer'))).toBeInTheDocument()
    expect(screen.getAllByText(i18nT('components.questionCard.dismiss_hint')).some(el => !el.classList.contains('sr-only'))).toBe(true)
    // The chat's Submit takes a press at once.
    fireEvent.click(screen.getByText('Groceries'))
    expect(screen.getByText('Submit').closest('button')).not.toHaveAttribute('aria-disabled')
  })
})
