/**
 * The Permissions card's compact layout, as the desktop agent's panel shows it
 * under the summoned row: the title in muted words, 30 pt rows on the panel's
 * columns that put a wide action on the next line, Allow as the card's primary
 * pill and Allowed as the ok word, with the info tip kept. And
 * `useGrantsNeedPerson`, which the panel reads to widen the row above the
 * card: it shares the card's read and rereads nothing itself.
 */
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act, screen, waitFor, within } from '@testing-library/react'
import { renderHookWithProviders, renderWithProviders } from '../../test/helpers'
import PermissionsCard, { useGrantsNeedPerson } from './PermissionsCard'

type Win = { computerUseGrantAPI?: { ask: (grant: string) => Promise<unknown>; state?: () => Promise<unknown>; onChanged?: (cb: () => void) => () => void } }
const win = window as unknown as Win

/** The desktop app's grant bridge, answering each read with *readings*. */
function withBridge(readings: Record<string, unknown> | (() => Promise<Record<string, unknown>>)) {
  const state = vi.fn(async () => (typeof readings === 'function' ? readings() : readings))
  const onChanged = vi.fn(() => () => {})
  win.computerUseGrantAPI = { ask: vi.fn(async () => 'asked'), state, onChanged }
  return { state, onChanged }
}

afterEach(() => {
  delete win.computerUseGrantAPI
  vi.restoreAllMocks()
})

describe('PermissionsCard: compact', () => {
  it('draws the panel\'s rows: the muted title, 30 pt rows at the words column, Allow as the primary pill', async () => {
    withBridge({ accessibility: 'granted', screen_recording: 'missing' })
    renderWithProviders(<PermissionsCard compact />)
    const card = await screen.findByTestId('permissions-card')
    expect(card).toHaveAttribute('data-compact', 'true')
    const title = card.firstElementChild as HTMLElement
    expect(title).toHaveTextContent(/^Permissions$/)
    expect(title).toHaveClass('h-5.5', 'pl-11', 'text-[12px]', 'text-muted')
    for (const grant of ['accessibility', 'screen_recording']) {
      expect(screen.getByTestId(`permissions-row-${grant}`)).toHaveClass('min-h-7.5', 'pl-11', 'pr-2')
      // The info tip stays beside the name macOS gives the pane.
      expect(within(screen.getByTestId(`permissions-row-${grant}`)).getByTestId(`permissions-hint-${grant}`)).toBeInTheDocument()
    }
    const allow = screen.getByTestId('permissions-allow-screen_recording')
    expect(allow).toHaveTextContent(/^Allow$/)
    expect(allow).toHaveClass('rounded-full', 'bg-accent', 'text-[12px]')
    const allowed = screen.getByTestId('permissions-on-accessibility')
    expect(allowed).toHaveTextContent(/^Allowed$/)
    expect(allowed).toHaveClass('text-ok-text', 'font-medium')
  })

  it('a row whose name and action do not fit puts the action on the next line, at the right end, and the name never shrinks under its tip', async () => {
    withBridge({ accessibility: 'missing', screen_recording: 'restart' })
    renderWithProviders(<PermissionsCard compact />)
    for (const grant of ['accessibility', 'screen_recording']) {
      const row = await screen.findByTestId(`permissions-row-${grant}`)
      expect(row).toHaveClass('flex-wrap', 'justify-end')
      // The name takes the row's room but keeps its own words' width: no
      // flex-1 basis and no min-w-0, so the action wraps before the name shrinks.
      const name = row.firstElementChild as HTMLElement
      expect(name).toHaveClass('grow')
      expect(name).not.toHaveClass('flex-1')
      expect(name).not.toHaveClass('min-w-0')
    }
  })

  it('without the prop, the card keeps its own layout', async () => {
    withBridge({ accessibility: 'missing', screen_recording: 'missing' })
    renderWithProviders(<PermissionsCard />)
    const card = await screen.findByTestId('permissions-card')
    expect(card).not.toHaveAttribute('data-compact')
    expect(screen.getByTestId('permissions-row-accessibility')).not.toHaveClass('min-h-7.5')
    expect(screen.getByTestId('permissions-allow-accessibility')).not.toHaveClass('bg-accent')
  })

  it('a read that fails keeps its error line and Retry at the words column', async () => {
    withBridge(async () => { throw new Error('gate') })
    renderWithProviders(<PermissionsCard compact onlyWhenNeeded />)
    const card = await screen.findByTestId('permissions-card')
    expect(card).toHaveAttribute('data-state', 'error')
    expect(screen.getByTestId('permissions-retry').parentElement).toHaveClass('pl-11')
  })
})

describe('useGrantsNeedPerson', () => {
  it.each([
    ['a grant is missing', { accessibility: 'granted', screen_recording: 'missing' }, true],
    ['both grants are on', { accessibility: 'granted', screen_recording: 'granted' }, false],
  ])('while %s it reads %s', async (_, readings, needed) => {
    withBridge(readings)
    const { result } = renderHookWithProviders(() => useGrantsNeedPerson())
    await waitFor(() => expect(result.current).toBe(needed))
  })

  it('reads true when the read fails, as the card then shows its error', async () => {
    withBridge(async () => { throw new Error('gate') })
    const { result } = renderHookWithProviders(() => useGrantsNeedPerson())
    await waitFor(() => expect(result.current).toBe(true))
  })

  it('reads false with no bridge, and reads nothing', async () => {
    const { result } = renderHookWithProviders(() => useGrantsNeedPerson())
    await act(async () => {})
    expect(result.current).toBe(false)
  })

  it('shares the card\'s read and listens for no change itself', async () => {
    const { state, onChanged } = withBridge({ accessibility: 'missing', screen_recording: 'missing' })
    const { result } = renderHookWithProviders(() => useGrantsNeedPerson())
    await waitFor(() => expect(result.current).toBe(true))
    expect(state).toHaveBeenCalledTimes(1)
    expect(onChanged).not.toHaveBeenCalled()
  })
})
