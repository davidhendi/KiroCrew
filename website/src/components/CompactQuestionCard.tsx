/**
 * The compact `ask_question` card, as the desktop agent's panel shows it: 340
 * pt wide, on the panel's columns (the slot at 40 pt, the words at 72 pt).
 *
 * - The head row: the host's `lead` (the run's Stop) in the slot, the agent's
 *   header as a quiet uppercase prefix, the question, and on a card of several
 *   questions the page (`1/2`) between Previous question and Next question.
 * - The choices as pills, a check on the chosen one; a `multiSelect`
 *   question's pills carry boxes, any number of them on.
 * - One answer row: Custom answer, Dismiss, then Submit, or Next until the
 *   last page. On the last page of several, `{n} still unanswered` under it.
 * - Under them, what Dismiss does to the run, in one quiet line: it goes on
 *   without an answer. The label alone reads as "hide this for now".
 * - `{n} characters left` only in the answer's last 20 characters, and
 *   `Answer cut at {n} characters` when a paste reaches the limit.
 *
 * The head row stays where it is: a card taller than the room its host gives
 * it scrolls only its body (the choices and the rows under them), so the
 * `lead` in the slot is always in view.
 *
 * The selection rule is said to assistive technology only. Nothing takes the
 * focus when the card comes, and Submit, Next and Enter in the answer take no
 * press while the card's arm (`arm`) runs. The answers are the chat card's
 * (`useQuestionCard`).
 */
import { memo, useId, type ReactNode } from 'react'
import { Check, ChevronLeft, ChevronRight } from 'lucide-react'
import { Btn, IconButton, Input } from './ui'
import { i18nT } from '../i18n/t'
import { useLanguageGeneration } from '../i18n/useLanguageGeneration'
import { ASK_MAX_ANSWER_LEN, NATIVE_MAX_ANSWER_LEN } from '../utils/askQuestionTool'
import { useQuestionCard, type Question } from './useQuestionCard'
import { ArmFade, usePressArm, type PressArmOptions } from './pressArm'
import { CARD_BUTTON_SM, CARD_BUTTON_TONE, CARD_FOCUS } from './compactCard'

/** How near the limit, in characters, the count of what is left shows. */
const CHARS_LEFT_FROM = 20

export interface CompactQuestionCardProps {
  questions: Question[]
  /** Present only when this card blocks an ask_question tool call. */
  askId?: string
  onSubmit: (answers: Record<string, string>) => void
  /** Stored answers to show again when a still-pending card remounts. */
  draftAnswers?: Record<string, string>
  /** Unblock the agent with no answer, or take a card that blocks nothing off screen. */
  onDismiss?: () => void
  /** True while a submission is in flight, or while the host holds the card closed. */
  busy?: boolean
  /** Publishes the unsent answers so owners can restore them if authority disappears. */
  onDraftChange?: (answers: Record<string, string>) => void
  /** The head row's first control, in the slot: the run's Stop. */
  lead?: ReactNode
  /** How Submit, Next and Enter in the answer arm. */
  arm: PressArmOptions
}

function CompactQuestionCard({ questions, askId, onSubmit, draftAnswers, onDismiss, busy = false, onDraftChange, lead, arm }: CompactQuestionCardProps) {
  useLanguageGeneration() // memo() bails out of the provider-level repaint; subscribe directly
  const press = usePressArm(arm)
  const answerLimit = askId ? ASK_MAX_ANSWER_LEN : NATIVE_MAX_ANSWER_LEN
  const card = useQuestionCard({ questions, onSubmit, draftAnswers, busy, onDraftChange, ready: press.ready })
  const { q, page, paged, isLast, selections, questionTextId, selectionRuleId, allAnswered, unansweredCount } = card
  const dismissHintId = `${useId()}-dismiss`
  const multi = q.multiSelect ?? false
  const waiting = !press.armed
  const customLength = card.customValue.length
  const atLimit = customLength >= answerLimit
  const showCharsLeft = customLength >= answerLimit - CHARS_LEFT_FROM
  const commit = (act: () => void) => () => { if (press.ready()) act() }
  return (
    <div ref={press.ref} className="flex min-h-0 w-85 max-w-full flex-col" data-testid="compact-question-card" data-armed={press.armed ? 'true' : 'false'}>
      <div className="flex min-h-9 shrink-0 items-start gap-2 pr-2 pl-10" data-testid="compact-question-head">
        <span className="mt-1.5 inline-flex h-6 min-w-6 shrink-0 items-center justify-center">{lead}</span>
        <span className="flex-1" />
        {paged && (
          <span className="mt-1.5 inline-flex shrink-0 items-center gap-0.5 text-[12px] text-muted">
            <IconButton
              ref={card.prevArrowRef}
              aria-label={i18nT('components.questionCard.previous_question')}
              title={i18nT('components.questionCard.previous_question')}
              onClick={card.previous}
              disabled={page === 0}
              className="inline-flex size-6 items-center justify-center rounded-full p-0"
            >
              <ChevronLeft size={14} aria-hidden="true" />
            </IconButton>
            {/* Announced on change: the question swaps without a focus move. */}
            <span aria-live="polite" aria-atomic="true" className="tabular-nums select-none">
              <span className="sr-only">{i18nT('components.questionCard.question_x_of_y', { current: page + 1, total: questions.length })}</span>
              <span aria-hidden="true">{page + 1}/{questions.length}</span>
            </span>
            <IconButton
              ref={card.nextArrowRef}
              aria-label={i18nT('components.questionCard.next_question')}
              title={i18nT('components.questionCard.next_question')}
              onClick={card.forward}
              disabled={isLast}
              className="inline-flex size-6 items-center justify-center rounded-full p-0"
            >
              <ChevronRight size={14} aria-hidden="true" />
            </IconButton>
          </span>
        )}
      </div>
      {/* The body: what scrolls under the head row. */}
      <div className="min-h-0 overflow-y-auto" data-testid="compact-question-body">
        {/* The question scrolls with its answers, so a long one cannot push them off the panel. */}
        <p className="pr-2.5 pl-18 text-[13px] leading-4.5 font-medium break-words text-text-strong">
          {q.header && <span className="mr-1.5 text-[11px] font-medium tracking-[.04em] text-muted uppercase" data-testid="compact-question-header">{q.header}</span>}
          <span id={questionTextId}>{q.question}</span>
        </p>
        {/* Named by the question and described by its selection rule; each
            choice says its state with aria-pressed. The panel can put the focus
            on the group (the tray's Ask while the card waits), outside the Tab
            order. */}
        <div role="group" tabIndex={-1} aria-labelledby={questionTextId} aria-describedby={selectionRuleId} className="flex flex-wrap gap-1.5 pt-1.5 pr-2.5 pl-18" {...CARD_FOCUS} data-testid="compact-question-choices">
          <span id={selectionRuleId} className="sr-only">
            {multi ? i18nT('components.questionCard.select_many_rule') : i18nT('components.questionCard.select_one_rule')}
          </span>
          {q.options.map(opt => {
            const on = !!selections[page]?.has(opt.label)
            return (
              <Btn
                key={opt.label}
                type="button"
                aria-pressed={on}
                title={opt.description || undefined}
                onClick={() => card.toggleOption(page, opt.label, multi)}
                className={`${CARD_BUTTON_SM} max-w-full text-left break-words ${on ? 'border-accent bg-accent-subtle text-text-strong hover:border-accent hover:bg-accent-subtle' : CARD_BUTTON_TONE}`}
              >
                {multi ? (
                  <span aria-hidden="true" className={`inline-grid size-3 shrink-0 place-items-center rounded-[3px] ${on ? 'bg-accent text-accent-fg' : 'border-[1.5px] border-border-strong'}`}>
                    {on && <Check size={9} strokeWidth={3} />}
                  </span>
                ) : on && <Check size={12} className="shrink-0" aria-hidden="true" />}
                <span className="min-w-0">{opt.label}</span>
              </Btn>
            )
          })}
        </div>
        <div className="flex items-center justify-end gap-1 py-2 pr-2 pl-18">
          {!q.choicesOnly && (
            <Input
              ref={card.bindCustomInput}
              type="text"
              aria-label={i18nT('components.questionCard.custom_answer')}
              placeholder={i18nT('components.questionCard.custom_answer')}
              maxLength={answerLimit}
              value={card.customValue}
              onChange={card.onCustomChange}
              {...card.composition}
              onKeyDown={card.onCustomKeyDown}
              className="h-7 min-w-24 flex-1 rounded-[14px] border-border-strong bg-bg-accent px-3 py-0 text-[13px] placeholder:text-muted"
              data-testid="compact-question-answer"
            />
          )}
          {onDismiss && (
            <Btn
              type="button"
              onClick={onDismiss}
              disabled={busy}
              aria-label={i18nT('components.questionCard.dismiss_question_without_answering')}
              aria-describedby={dismissHintId}
              className={`${CARD_BUTTON_SM} border-transparent px-2 text-muted hover:border-transparent hover:bg-transparent hover:text-text`}
              data-testid="compact-question-dismiss"
            >
              {i18nT('components.questionCard.dismiss')}
            </Btn>
          )}
          <ArmFade arm={press}>
            {isLast ? (
              <Btn primary type="button" onClick={commit(card.handleSubmit)} disabled={!allAnswered || busy} aria-disabled={waiting || undefined} className={CARD_BUTTON_SM} data-testid="compact-question-submit">
                {i18nT('components.questionCard.submit')}
              </Btn>
            ) : (
              <Btn primary type="button" onClick={commit(card.advance)} disabled={busy || !card.isAnswered(page)} aria-disabled={waiting || undefined} className={CARD_BUTTON_SM} data-testid="compact-question-next">
                {i18nT('components.questionCard.next')}
              </Btn>
            )}
          </ArmFade>
        </div>
        {paged && isLast && unansweredCount > 0 && (
          <p className="-mt-1 pr-2 pb-2 pl-18 text-[12px] leading-4 text-muted" data-testid="compact-question-unanswered">
            {i18nT('components.questionCard.n_still_unanswered', { count: unansweredCount })}
          </p>
        )}
        {/* Always mounted, so the live region is there before the count lands in it. */}
        <p aria-live="polite" className="-mt-1 pr-2 pb-2 pl-18 text-[12px] leading-4 text-muted empty:hidden" data-testid="custom-answer-chars-left">
          {atLimit
            ? i18nT('components.questionCard.answer_at_limit', { count: answerLimit })
            : showCharsLeft && i18nT('components.questionCard.chars_left', { count: answerLimit - customLength })}
        </p>
        {onDismiss && (
          <p id={dismissHintId} className="-mt-1 pr-2.5 pb-2 pl-18 text-[12px] leading-4 text-muted" data-testid="compact-question-dismiss-hint">
            {i18nT('components.questionCard.dismiss_hint_short')}
          </p>
        )}
      </div>
    </div>
  )
}

export default memo(CompactQuestionCard)
