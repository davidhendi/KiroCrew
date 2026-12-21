/**
 * The one-row faces around the orb (`DesktopAgentOrb.tsx`): the orb is named
 * for what a press does on each face; Stop is the first tab stop on every
 * live face, a send on its way included, and the orb the last; a run's row,
 * the run's face or the opened run's head row, holds at most three controls,
 * Stop, the one its state calls for and the orb, whatever the state; a press
 * anywhere on a run's face opens the island on its release, when the press
 * began on the face, so a click the browser drops (what was under the
 * pointer changed between the press and the release) still opens it; Stop,
 * Resume and Send what you said take their own presses; and the face the
 * surface leaves, fading over the run's face, never takes the press. The
 * faces inside the whole panel are `DesktopAgentPage.test.tsx`'s.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { i18nT } from '../../i18n/t'
import { carryFocus } from '../../lib/quietFocusReturn'
import DesktopAgentSurface from './DesktopAgentSurface'
import { SurfaceGhost } from './DesktopAgentGhost'
import { IslandHead, Mark, RestOrb, useCapsulePress, type CapsulePress } from './DesktopAgentOrb'
import { PauseControl, SLOT_GLYPHS, SlotGlyph, StopButton } from './DesktopAgentSlot'
import type { OrbSlot } from './orbRuling'
import type { DesktopAgentPanel } from './useDesktopAgentPanel'
import type { IslandFit } from './useIslandWindow'
import type { IslandEnding, IslandView, IslandViewState } from './useIslandView'

let expand: ReturnType<typeof vi.fn<() => void>>
let stop: ReturnType<typeof vi.fn<() => Promise<void>>>
let resume: ReturnType<typeof vi.fn<() => Promise<void>>>
let see: ReturnType<typeof vi.fn<() => void>>
let hold: ReturnType<typeof vi.fn<(on: boolean) => void>>

type HandsFreeFace = { holding: boolean; heard?: string | null; takeHeard: () => boolean; open?: boolean }
interface PanelCase { live?: boolean; run?: 'running' | 'paused' | 'idle'; stopping?: boolean; sendingWords?: string; handsFree?: HandsFreeFace }
const panelFor = ({ live = true, run = 'running', stopping = false, sendingWords = '', handsFree = { holding: false, takeHeard: () => false } }: PanelCase = {}): DesktopAgentPanel =>
  ({ live, run, stopping, sending: sendingWords !== '', sendingWords, stop, resume, pause: async () => {}, startNew: () => {}, feed: { steps: [{}], reply: '' }, stopListening: () => {}, stopReply: () => {}, speaking: false, handsFree: { open: false, level: 0, pulse: 0, ...handsFree } }) as unknown as DesktopAgentPanel
const viewWith = (caption: string, ending: IslandEnding | null = null): IslandViewState =>
  ({ view: 'mark', expanded: false, ending, unread: ending, fading: false, caption, expand, collapse: () => {}, see, hold }) as unknown as IslandViewState

function MarkAt({ caption, run = 'running', press, handsFree, ending = null, slot = 'stop', still = true, sendingWords, stopping, revealed }: { caption: string; run?: 'running' | 'paused'; press?: CapsulePress; handsFree?: HandsFreeFace; ending?: IslandEnding | null; slot?: OrbSlot; still?: boolean; sendingWords?: string; stopping?: boolean; revealed?: boolean }) {
  const own = useCapsulePress(expand)
  const panel = panelFor({ live: ending === null, run: ending === null ? run : 'idle', handsFree, sendingWords, stopping })
  return <Mark panel={panel} view={viewWith(caption, ending)} slot={slot} status="Working in Notes" step="Click in Notes" stopping={stopping === true} still={still} press={press ?? own} revealed={revealed} />
}

/** The opened run's head row. */
function HeadAt({ live = true, run = 'running', handsFree }: { live?: boolean; run?: 'running' | 'paused'; handsFree?: HandsFreeFace }) {
  const panel = panelFor({ live, run: live ? run : 'idle', handsFree })
  return <IslandHead panel={panel} view={viewWith('')} slot={live ? 'stop' : 'done'} status="Working in Notes" step="" stopping={false} control={<PauseControl panel={panel} />} />
}

/** A primary press on *el*, released on *to* (the same element unless named), with no `click`: the browser's when it drops one. */
const pressDown = (el: Element) => fireEvent.pointerDown(el, { pointerId: 1, button: 0 })
const release = (el: Element) => fireEvent.pointerUp(el, { pointerId: 1, button: 0 })
/** The face's tab stops, in order. */
const tabStops = () => screen.getAllByRole('button').map(b => b.dataset.testid)

beforeEach(() => {
  expand = vi.fn()
  stop = vi.fn(async () => {})
  resume = vi.fn(async () => {})
  see = vi.fn()
  hold = vi.fn()
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('the orb: its name says what a press does', () => {
  it('at rest it is Ask Kiro Crew, and a press opens typing', () => {
    const open = vi.fn()
    render(<RestOrb onOpen={open} />)
    const orb = screen.getByTestId('desktop-agent-orb')
    expect(orb).toHaveAccessibleName(i18nT('desktopAgent.ask'))
    expect(orb).not.toHaveAttribute('aria-expanded')
    fireEvent.click(orb)
    expect(open).toHaveBeenCalledTimes(1)
  })

  it.each([
    ['live', null],
    ['done', 'done'],
    ['stopped', 'stopped'],
    ['not done', 'not-done'],
  ] as const)('on a run\'s face (%s) it is Steps, closed, and a press opens the run', (_case, ending) => {
    render(<MarkAt caption="" ending={ending} slot={ending ? 'done' : 'stop'} />)
    const orb = screen.getByTestId('desktop-agent-mark')
    expect(orb).toHaveAccessibleName(i18nT('desktopAgent.panel.steps'))
    expect(orb).toHaveAttribute('aria-expanded', 'false')
    fireEvent.click(orb)
    expect(expand).toHaveBeenCalledTimes(1)
  })

  it.each([
    ['between steps', {}],
    ['sending', { sendingWords: 'open Notes' }],
    ['paused', { run: 'paused' as const }],
    ['stopping', { stopping: true }],
    ['with a session open', { handsFree: { holding: false, takeHeard: () => false, open: true } }],
    ['done', { ending: 'done' as const, slot: 'done' as const }],
    ['done, with a reply', { ending: 'done' as const, slot: 'done' as const, caption: 'I added milk to your Groceries note.' }],
    ['stopped', { ending: 'stopped' as const, slot: 'stopped' as const }],
    ['not done', { ending: 'not-done' as const, slot: 'notdone' as const }],
  ])('on a run\'s face (%s), at rest, a chevron after the words says a press opens the run', (_case, props) => {
    render(<MarkAt caption="" still={false} {...props} />)
    expect(screen.getByTestId('desktop-agent-mark-face')).toHaveAttribute('data-revealed', 'false')
    const cue = screen.getByTestId('desktop-agent-open-cue')
    expect(cue).toHaveAttribute('aria-hidden', 'true')
    expect(screen.getByTestId('desktop-agent-chip').contains(cue)).toBe(true)
    // Not a control: the orb is still the face's one way in.
    expect(cue.closest('button')).toBeNull()
  })

  it('the orb at rest opens typing, not a run: no chevron', () => {
    render(<RestOrb onOpen={() => {}} />)
    expect(screen.queryByTestId('desktop-agent-open-cue')).toBeNull()
  })
})

describe('Mark: Stop is the first tab stop on every live face', () => {
  const keep: HandsFreeFace = { holding: true, heard: 'did you see the game', takeHeard: () => true, open: true }
  it.each([
    ['working between steps', {}, ['desktop-agent-stop', 'desktop-agent-mark']],
    ['working, with a step', { caption: 'Click in Notes' }, ['desktop-agent-stop', 'desktop-agent-mark']],
    ['sending', { sendingWords: 'open Notes' }, ['desktop-agent-stop', 'desktop-agent-mark']],
    ['paused', { run: 'paused' as const }, ['desktop-agent-stop', 'desktop-agent-resume', 'desktop-agent-mark']],
    ['stopping', { stopping: true }, ['desktop-agent-stop', 'desktop-agent-mark']],
    ['with a session open', { handsFree: { holding: false, takeHeard: () => false, open: true } }, ['desktop-agent-stop', 'desktop-agent-stop-listening', 'desktop-agent-mark']],
    ['with words kept', { handsFree: keep }, ['desktop-agent-stop', 'desktop-agent-take-heard', 'desktop-agent-mark']],
    ['paused, with a session open', { run: 'paused' as const, handsFree: { holding: false, takeHeard: () => false, open: true } }, ['desktop-agent-stop', 'desktop-agent-resume', 'desktop-agent-mark']],
    ['paused, with words kept', { run: 'paused' as const, handsFree: keep }, ['desktop-agent-stop', 'desktop-agent-take-heard', 'desktop-agent-mark']],
    ['revealed', { revealed: true }, ['desktop-agent-stop', 'desktop-agent-pause', 'desktop-agent-mark']],
  ])('%s', (_case, props, stops) => {
    render(<MarkAt caption="" {...props} />)
    expect(tabStops()).toEqual(stops)
  })

  it('sending, the words on their way show beside Stop in full until the send is answered, and Stop stops', () => {
    render(<MarkAt caption="" still={false} sendingWords="open Notes" />)
    const words = screen.getByTestId('desktop-agent-chip-word')
    expect(words).toHaveTextContent('open Notes')
    // No fade or slide of their own: while they hold the face's width they
    // show, and they leave with the surface's one motion.
    expect(words.style.opacity).toBe('')
    expect(words.style.transform).toBe('')
    fireEvent.click(screen.getByTestId('desktop-agent-stop'))
    expect(stop).toHaveBeenCalledTimes(1)
    expect(expand).not.toHaveBeenCalled()
  })

  it('a Stop on its way keeps the slot\'s box, busy', () => {
    render(<MarkAt caption="" stopping />)
    const button = screen.getByTestId('desktop-agent-stop')
    expect(button).toHaveAttribute('data-stop-busy', 'true')
    expect(button).toHaveAttribute('aria-busy', 'true')
    expect(button).toHaveClass('h-6')
    // The spinner takes the square's place; the word stays.
    expect(button.querySelector('.lucide-square')).toBeNull()
    expect(within(button).getByTestId('desktop-agent-stop-word')).toHaveTextContent('Stop')
    // The spinner in the square's place is lucide's, never a hand-drawn one.
    expect(button.querySelector('[data-desktop-agent-spinner] svg')).toHaveClass('lucide-loader-circle')
    expect(screen.getByTestId('desktop-agent-chip-word')).toHaveTextContent(i18nT('desktopAgent.panel.status_stopping'))
  })

  it('between steps the face is the orb and Stop alone; under reduced motion the state word shows', () => {
    const view = render(<MarkAt caption="" still={false} />)
    expect(screen.queryByTestId('desktop-agent-chip-word')).toBeNull()
    view.rerender(<MarkAt caption="" still />)
    expect(screen.getByTestId('desktop-agent-chip-word')).toHaveTextContent('Working in Notes')
  })

  it('paused, it reads Paused and the step, with Resume at the far end', () => {
    render(<MarkAt caption="" run="paused" />)
    expect(screen.getByTestId('desktop-agent-chip-word')).toHaveTextContent('Paused · Click in Notes')
  })

  it('paused, the step shows in whole words or not at all: never a cut word', () => {
    render(<MarkAt caption="" run="paused" />)
    const words = screen.getByTestId('desktop-agent-chip-word')
    // One line tall, its words wrapping out of sight where the row has no room.
    expect(words).toHaveClass('h-4.5', 'leading-4.5', 'overflow-hidden', 'whitespace-normal')
    expect(words.className).not.toMatch(/truncate|ellipsis|nowrap/)
    // The dot keeps to the step's first word, so with no room for that word
    // the face says Paused alone.
    expect(words.textContent).toBe('Paused ·\u00a0Click in Notes')
  })
})

describe('a run\'s row holds at most three controls: Stop, one for the state and the orb', () => {
  type Case = { run: 'running' | 'paused'; revealed: boolean; session: boolean; holding: boolean }
  const cases: Case[] = []
  for (const run of ['running', 'paused'] as const) {
    for (const revealed of [false, true]) {
      for (const session of [false, true]) {
        for (const holding of [false, true]) cases.push({ run, revealed, session, holding })
      }
    }
  }
  const label = (c: Case) => [c.run, c.revealed && 'revealed', c.session && 'session', c.holding && 'holding'].filter(Boolean).join(', ')
  const handsFreeOf = (c: Case): HandsFreeFace => ({ holding: c.holding, heard: c.holding ? 'did you see the game' : null, takeHeard: () => true, open: c.session })
  /** The one control the state calls for, first that applies: kept words,
   *  Resume, Pause (the run's face only once revealed), Stop listening (the
   *  run's face only). */
  const slotOf = (c: Case, face: 'mark' | 'head') => {
    if (c.holding) return ['desktop-agent-take-heard']
    if (c.run === 'paused') return ['desktop-agent-resume']
    if (face === 'head') return ['desktop-agent-pause']
    if (c.session) return ['desktop-agent-stop-listening']
    return c.revealed ? ['desktop-agent-pause'] : []
  }

  it.each(cases.map(c => [label(c), c] as const))('the run\'s face, %s', (_label, c) => {
    render(<MarkAt caption="" run={c.run} revealed={c.revealed} handsFree={handsFreeOf(c)} />)
    expect(tabStops()).toEqual(['desktop-agent-stop', ...slotOf(c, 'mark'), 'desktop-agent-mark'])
    expect(tabStops().length).toBeLessThanOrEqual(3)
  })

  it.each(cases.filter(c => !c.revealed).map(c => [label(c), c] as const))('the opened run\'s head row, %s', (_label, c) => {
    render(<HeadAt run={c.run} handsFree={handsFreeOf(c)} />)
    expect(tabStops()).toEqual(['desktop-agent-stop', ...slotOf(c, 'head'), 'desktop-agent-collapse'])
  })

  it('an opened run that is over keeps kept words, New and the orb', () => {
    render(<HeadAt live={false} handsFree={{ holding: true, heard: 'did you see the game', takeHeard: () => true, open: true }} />)
    expect(tabStops()).toEqual(['desktop-agent-take-heard', 'desktop-agent-new', 'desktop-agent-collapse'])
  })
})

describe('Mark: an ending', () => {
  it('done with a reply: the check in the slot and up to three lines of the reply', () => {
    render(<MarkAt caption="I added milk to your Groceries note." ending="done" slot="done" />)
    expect(screen.getByTestId('desktop-agent-slot')).toHaveAttribute('data-desktop-agent-slot', 'done')
    expect(screen.getByTestId('desktop-agent-caption')).toHaveClass('line-clamp-3')
    expect(screen.queryByTestId('desktop-agent-stop')).toBeNull()
  })

  it('not done with a reason: the reason reads in full, up to three lines, as a reply does', () => {
    render(<MarkAt caption="I could not add milk: the checklist in Groceries is locked by another editor." ending="not-done" slot="notdone" />)
    const caption = screen.getByTestId('desktop-agent-caption')
    expect(caption).toHaveTextContent('· I could not add milk: the checklist in Groceries is locked by another editor.')
    expect(caption.closest('.line-clamp-3')).not.toBeNull()
    expect(caption.closest('.truncate')).toBeNull()
    expect(screen.getByTestId('desktop-agent-chip-word')).toHaveTextContent('Not done')
  })

  it('hovering it sees it and holds its time; leaving lets it go; a press or a focus sees it too', () => {
    render(<MarkAt caption="It is 4." ending="done" slot="done" />)
    const face = screen.getByTestId('desktop-agent-mark-face')
    fireEvent.pointerEnter(face)
    expect(see).toHaveBeenCalledTimes(1)
    expect(hold).toHaveBeenLastCalledWith(true)
    fireEvent.pointerLeave(face)
    expect(hold).toHaveBeenLastCalledWith(false)
    pressDown(face)
    expect(see).toHaveBeenCalledTimes(2)
    fireEvent.focus(screen.getByTestId('desktop-agent-mark'))
    expect(see).toHaveBeenCalledTimes(3)
  })

  it('a focus inside it holds its time too, through a move within the face, and lets it go once it leaves', () => {
    render(<MarkAt caption="It is 4." ending="done" slot="done" />)
    const face = screen.getByTestId('desktop-agent-mark-face')
    const orb = screen.getByTestId('desktop-agent-mark')
    fireEvent.focus(orb)
    expect(see).toHaveBeenCalledTimes(1)
    expect(hold).toHaveBeenLastCalledWith(true)
    // The focus moves to another element of the face: still held.
    hold.mockClear()
    fireEvent.blur(orb, { relatedTarget: screen.getByTestId('desktop-agent-chip') })
    expect(hold).not.toHaveBeenCalled()
    // The pointer comes and goes while the focus is inside: still held.
    fireEvent.pointerEnter(face)
    fireEvent.pointerLeave(face)
    expect(hold).toHaveBeenLastCalledWith(true)
    // The focus leaves the face: let go.
    fireEvent.blur(orb, { relatedTarget: null })
    expect(hold).toHaveBeenLastCalledWith(false)
    // And the pointer over it holds it again on its own.
    fireEvent.pointerEnter(face)
    expect(hold).toHaveBeenLastCalledWith(true)
    fireEvent.pointerLeave(face)
    expect(hold).toHaveBeenLastCalledWith(false)
  })

  it('a focus the panel carries to its orb neither sees nor holds it; the person\'s own focus there does', () => {
    render(<MarkAt caption="It is 4." ending="done" slot="done" />)
    const orb = screen.getByTestId('desktop-agent-mark')
    act(() => { carryFocus(orb) })
    expect(document.activeElement).toBe(orb)
    expect(see).not.toHaveBeenCalled()
    expect(hold).not.toHaveBeenCalled()
    act(() => { orb.blur() })
    act(() => { orb.focus() })
    expect(see).toHaveBeenCalledTimes(1)
    expect(hold).toHaveBeenLastCalledWith(true)
  })

  it('a live face neither sees nor holds anything', () => {
    render(<MarkAt caption="Click in Notes" />)
    fireEvent.pointerEnter(screen.getByTestId('desktop-agent-mark-face'))
    expect(see).not.toHaveBeenCalled()
    expect(hold).not.toHaveBeenCalled()
  })
})

describe('Mark: a press on the face', () => {
  it('opens the island on the release, on the word, on the caption or on the room between them, with no click', () => {
    const view = render(<MarkAt caption="" />)
    for (const caption of ['', 'Look at Calculator']) {
      view.rerender(<MarkAt caption={caption} />)
      for (const id of [caption ? 'desktop-agent-caption' : 'desktop-agent-chip-word', 'desktop-agent-mark-face', 'desktop-agent-chip']) {
        const el = screen.getByTestId(id)
        pressDown(el)
        expect(expand).not.toHaveBeenCalled()
        release(el)
        expect(expand).toHaveBeenCalledTimes(1)
        expand.mockClear()
      }
    }
  })

  it('the caption and the word change between the press and the release, and the island still opens', () => {
    const view = render(<MarkAt caption="Look at Calculator" />)
    pressDown(screen.getByTestId('desktop-agent-caption'))
    view.rerender(<MarkAt caption="" run="paused" />)
    release(screen.getByTestId('desktop-agent-chip-word'))
    expect(expand).toHaveBeenCalledTimes(1)
  })

  it('a caption that goes away between the press and the release still opens it', async () => {
    const view = render(<MarkAt caption="Look at Calculator" />)
    pressDown(screen.getByTestId('desktop-agent-caption'))
    view.rerender(<MarkAt caption="" />)
    await act(async () => { await Promise.resolve() })
    release(screen.getByTestId('desktop-agent-mark-face'))
    expect(expand).toHaveBeenCalledTimes(1)
  })

  it('a press whose caption left before the release opens it wherever the release lands', async () => {
    const view = render(<div data-testid="around"><MarkAt caption="Look at Calculator" /></div>)
    pressDown(screen.getByTestId('desktop-agent-caption'))
    view.rerender(<div data-testid="around"><MarkAt caption="" /></div>)
    await act(async () => { await Promise.resolve() })
    expect(screen.queryByTestId('desktop-agent-caption')).toBeNull()
    // The face loses its caption line: the release lands on what was under it.
    release(screen.getByTestId('around'))
    expect(expand).toHaveBeenCalledTimes(1)
    // One release, one open: the press is over.
    release(screen.getByTestId('around'))
    expect(expand).toHaveBeenCalledTimes(1)
  })

  it('Stop and Resume take their own presses and never open it', () => {
    render(<MarkAt caption="" run="paused" />)
    for (const id of ['desktop-agent-stop', 'desktop-agent-resume']) {
      const el = screen.getByTestId(id)
      pressDown(el)
      release(el)
      fireEvent.click(el)
    }
    expect(stop).toHaveBeenCalledTimes(1)
    expect(resume).toHaveBeenCalledTimes(1)
    expect(expand).not.toHaveBeenCalled()
  })

  it('a release with no press on the face, another button, another pointer or a cancelled press opens nothing', () => {
    render(<MarkAt caption="" />)
    const word = screen.getByTestId('desktop-agent-chip-word')
    release(word)
    fireEvent.pointerDown(word, { pointerId: 1, button: 2 })
    fireEvent.pointerUp(word, { pointerId: 1, button: 2 })
    fireEvent.pointerDown(word, { pointerId: 1, button: 0 })
    fireEvent.pointerUp(word, { pointerId: 2, button: 0 })
    pressDown(word)
    fireEvent.pointerCancel(word, { pointerId: 1 })
    release(word)
    expect(expand).not.toHaveBeenCalled()
  })
})

describe('Mark: Send with the kept words while a hands-free utterance waits for a press', () => {
  it('takes the words\' place in column C, named by Send and the words it sends; its press takes them and opens nothing', () => {
    const takeHeard = vi.fn(() => true)
    render(<MarkAt caption="Look at Calculator" handsFree={{ holding: true, heard: 'did you see the game', takeHeard }} />)
    expect(screen.queryByTestId('desktop-agent-caption')).toBeNull()
    const take = screen.getByTestId('desktop-agent-take-heard')
    expect(take).toHaveAccessibleName('Send “did you see the game”')
    expect(take).toHaveTextContent('Send “did you see the game”')
    // Stop stays first, and the orb last.
    expect(tabStops()).toEqual(['desktop-agent-stop', 'desktop-agent-take-heard', 'desktop-agent-mark'])
    pressDown(take)
    release(take)
    fireEvent.click(take)
    expect(takeHeard).toHaveBeenCalledTimes(1)
    expect(expand).not.toHaveBeenCalled()
  })
})

describe('Mark: with the ghost and the face the surface left over it', () => {
  const box = { width: 160, height: 80 }
  const fitFor = (held: boolean): IslandFit => ({ box, held, clamp: null, contentRef: () => {}, settled: () => {}, check: () => ({ held, clamp: null, box }) })
  /** The capsule and the surface share one press, as on the panel's page. */
  function OnSurface({ face, held = false }: { face: IslandView; held?: boolean }) {
    const press = useCapsulePress(expand)
    return (
      <DesktopAgentSurface face={face} fit={fitFor(held)} still={false} ghost={<SurfaceGhost mood="working" still={false} bob />} coverPress={{ mark: press.onPointerDown }}>
        {face === 'mark' ? <MarkAt caption="Look at Calculator" press={press} /> : (
          <div className="pointer-events-auto" data-testid="island-face"><button type="button">Allow</button></div>
        )}
      </DesktopAgentSurface>
    )
  }

  beforeEach(() => {
    vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(() => ({
      width: 480, height: 200, x: 0, y: 0, top: 0, left: 0, right: 480, bottom: 200, toJSON: () => ({}),
    }) as DOMRect)
  })

  it('neither takes a press, and a press on the capsule opens the island', () => {
    const view = render(<OnSurface face="island" />)
    view.rerender(<OnSurface face="mark" />)
    const copy = screen.getByTestId('desktop-agent-leaving').firstElementChild as HTMLElement
    expect(copy).not.toBeNull()
    expect(copy).toHaveAttribute('inert')
    for (const node of [copy, ...copy.querySelectorAll<HTMLElement>('*')]) expect(node.style.pointerEvents).toBe('none')
    // The ghost's art sits over the face's own orb button, and lets every press through to it.
    expect(screen.getByTestId('desktop-agent-ghost-spot')).toHaveClass('pointer-events-none')
    const caption = screen.getByTestId('desktop-agent-caption')
    pressDown(caption)
    release(caption)
    expect(expand).toHaveBeenCalledTimes(1)
    // The orb is a button of its own: its click opens the island.
    fireEvent.click(screen.getByTestId('desktop-agent-mark'))
    expect(expand).toHaveBeenCalledTimes(2)
  })

  it('a press on the copy of the capsule over a face that waits for room opens the island', () => {
    const view = render(<OnSurface face="mark" />)
    // A card came: the island waits for the window under the capsule's copy.
    view.rerender(<OnSurface face="island" held />)
    const layer = screen.getByTestId('desktop-agent-leaving')
    expect(layer.style.pointerEvents).toBe('auto')
    pressDown(layer)
    expect(expand).not.toHaveBeenCalled()
    release(layer)
    expect(expand).toHaveBeenCalledTimes(1)
  })

  it('a press on the capsule released after it changed to another face still opens the island', () => {
    const view = render(<OnSurface face="mark" />)
    pressDown(screen.getByTestId('desktop-agent-caption'))
    view.rerender(<OnSurface face="island" held />)
    expect(screen.queryByTestId('desktop-agent-mark-face')).toBeNull()
    release(screen.getByTestId('desktop-agent-leaving'))
    expect(expand).toHaveBeenCalledTimes(1)
  })

  it('a press on a copy of another face opens nothing', () => {
    const view = render(<OnSurface face="island" />)
    view.rerender(<OnSurface face="mark" held />)
    const layer = screen.getByTestId('desktop-agent-leaving')
    expect(layer.style.pointerEvents).toBe('auto')
    pressDown(layer)
    release(layer)
    expect(expand).not.toHaveBeenCalled()
  })
})

describe('the slot: Stop is a button, never a glyph', () => {
  // A tinted circle with a small square reads as a state light. Stop has an
  // edge no glyph has, on its own and with its word.
  it('no slot glyph has the Stop button\'s class list, nor its edge', () => {
    const glyphs = Object.keys(SLOT_GLYPHS) as OrbSlot[]
    expect(glyphs.length).toBeGreaterThan(0)
    for (const named of [false, true]) {
      const view = render(<StopButton panel={panelFor()} busy={false} named={named} />)
      const button = screen.getByTestId('desktop-agent-stop')
      const stopClasses = [...button.classList].sort().join(' ')
      expect(button).toHaveClass('border', 'h-6')
      expect(button).toHaveAccessibleName('Stop')
      view.unmount()
      for (const slot of glyphs) {
        const shown = render(<SlotGlyph slot={slot} />)
        const glyph = screen.getByTestId('desktop-agent-slot')
        expect([...glyph.classList].sort().join(' ')).not.toBe(stopClasses)
        expect(glyph).not.toHaveClass('border')
        shown.unmount()
      }
    }
  })
})
