/**
 * The "Tools without asking" card: hidden for an App with no approved
 * unattended tool (every App before `turns.unattended`), one plain line per approved
 * tool under the work it was approved for. A tool that still waits for the owner
 * is not shown, and the card states when the approval applies rather than claiming the
 * tools run now.
 */
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import type { ReactNode } from 'react'
import { MemoryRouter } from 'react-router-dom'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import AppDetailUnattendedTools, { approvedUnattended } from './AppDetailUnattendedTools'
import { unattendedAction } from '../components/appstore/crewApiScopes'
import { i18nT } from '../i18n/t'
import { confirmText, stubAppConfirm } from '../test/appConfirmStub'

const wrap = (children: ReactNode) => <MemoryRouter>{children}</MemoryRouter>
const APP = { appName: 'lens', label: 'Ledger Lens', enabled: true }
const CHATS = 'turns.unattended:fs_read'
const BOTS = 'turns.unattended.bots:fs_read'
const RUNS = "Runs without asking in its Bots' work"
const ASKS = "Asks you first in its Bots' work"

describe('AppDetailUnattendedTools', () => {
  it('renders nothing for an App with no approved unattended tool', () => {
    for (const approved of [undefined, [], ['responses:write', 'bots:chat'], ['turns.unattended:'], 'turns.unattended:fs_read']) {
      const { container, unmount } = render(wrap(<AppDetailUnattendedTools {...APP} approved={approved} />))
      expect(container.textContent, JSON.stringify(approved)).toBe('')
      unmount()
    }
  })

  it('lists each approved tool once, in plain words, and no scope', () => {
    render(wrap(<AppDetailUnattendedTools {...APP} approved={['responses:write', 'turns.unattended:fs_read', 'turns.unattended:@tracker/list_issues', 'turns.unattended:fs_read']} />))
    const rows = screen.getByTestId('app-unattended-tools-list').querySelectorAll('li')
    expect(rows).toHaveLength(2)
    expect(rows[0].textContent).toBe(unattendedAction('fs_read') + 'fs_read')
    expect(rows[1].textContent).toBe(unattendedAction('@tracker/list_issues') + '@tracker/list_issues')
    expect(screen.getByText(i18nT('pages.appDetailPage.unattended_title'))).toBeTruthy()
    expect(screen.getByText('Tools run without asking only while this App and its Crew API access are on.')).toBeTruthy()
    const card = screen.getByTestId('app-unattended-tools')
    expect(card.querySelectorAll('p')).toHaveLength(1)
    expect(card.textContent).not.toContain('waits for you to approve')
    expect(card.textContent).not.toContain('Turn this App off')
  })

  it('lets long MCP tool descriptions shrink and wrap', () => {
    const tool = `@tracker/${'a'.repeat(128)}`
    render(wrap(<AppDetailUnattendedTools {...APP} approved={[`turns.unattended:${tool}`]} />))
    expect(screen.getByText(unattendedAction(tool))).toHaveClass('min-w-0', '[overflow-wrap:anywhere]')
  })

  it('groups the tools by the work they were approved for', () => {
    render(wrap(<AppDetailUnattendedTools {...APP} approved={['turns.unattended:fs_read', 'turns.unattended:grep', 'turns.unattended.bots:fs_read']} />))
    const tools = (name: string) => [...screen.getByRole('region', { name }).querySelectorAll('code')].map(c => c.textContent)
    expect(tools('Runs without asking in the chats it starts')).toEqual(['fs_read', 'grep'])
    expect(tools(RUNS)).toEqual(['fs_read'])
  })

  it('shows no heading for work with no approved tool', () => {
    render(wrap(<AppDetailUnattendedTools {...APP} approved={['turns.unattended.bots:grep']} />))
    expect(screen.getAllByRole('heading', { level: 4 }).map(h => h.textContent)).toEqual([RUNS])
  })

  it('reads only unattended entries', () => {
    expect(approvedUnattended(['turns.unattended:grep', 'github:run', 7, 'turns.unattended:grep'])).toEqual(['turns.unattended:grep'])
  })

  describe("taking the Bots' part back", () => {
    let posts: { path: string; body: unknown }[]
    let answer: () => Response

    beforeEach(() => {
      posts = []
      answer = () => new Response(JSON.stringify({ ok: true, name: 'lens' }), { status: 200, headers: { 'Content-Type': 'application/json' } })
      vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
        posts.push({ path: new URL(String(input), 'http://localhost').pathname, body: JSON.parse(String(init?.body ?? 'null')) })
        return answer()
      }))
    })
    afterEach(() => { vi.unstubAllGlobals() })

    const bots = () => screen.getByRole('region', { name: RUNS })
    const asks = () => screen.getByRole('region', { name: ASKS })

    it("has one button, in the Bots' group, that sends only the take-back", async () => {
      const changed = vi.fn()
      render(wrap(<AppDetailUnattendedTools {...APP} approved={[CHATS, BOTS]} onChanged={changed} />))
      const button = screen.getByRole('button')
      expect(bots()).toContainElement(button)
      expect(button).toHaveTextContent('Make its Bots ask again')
      fireEvent.click(button)
      await waitFor(() => expect(changed).toHaveBeenCalled())
      expect(posts).toEqual([{ path: '/api/apps/lens/enable', body: { ownBotsUnattendedRevoke: true } }])
    })

    it('says a take-back that failed did not happen', async () => {
      answer = () => new Response(JSON.stringify({ error: 'the change was not saved; try again', code: 'own_bots_not_saved' }), { status: 500, headers: { 'Content-Type': 'application/json' } })
      const changed = vi.fn()
      render(wrap(<AppDetailUnattendedTools {...APP} approved={[CHATS, BOTS]} onChanged={changed} />))
      fireEvent.click(screen.getByRole('button'))
      expect(await screen.findByText(/Could not confirm that you took this back\. Its Bots may still use these tools without asking\. .*not saved/)).toBeInTheDocument()
      expect(changed).not.toHaveBeenCalled()
      expect(screen.queryByText(/You took this back/)).toBeNull()
      expect(screen.getByRole('button', { name: 'Make its Bots ask again' })).toBeEnabled()
    })

    it('shows what was taken back and asks before allowing only that again', async () => {
      const ask = stubAppConfirm(true)
      const changed = vi.fn()
      render(wrap(<AppDetailUnattendedTools {...APP} approved={[CHATS]} revoked={[BOTS]} onChanged={changed} />))
      // Nothing on the card says this part is approved.
      expect(screen.getByText('Tools without asking')).toBeInTheDocument()
      expect(screen.queryByText(RUNS)).toBeNull()
      expect(asks()).toHaveTextContent('You took this back. Its Bots ask you before they use the tools below.')
      expect(screen.queryByRole('button', { name: 'Make its Bots ask again' })).toBeNull()
      fireEvent.click(screen.getByRole('button', { name: 'Let its Bots skip asking' }))
      await waitFor(() => expect(changed).toHaveBeenCalled())
      expect(confirmText(ask.mock.calls[0][0])).toMatch(/lets its own Bots do the same\.[^]*\n\nIts own Bots: .+ without asking you/)
      const { grantsConsent } = posts[0].body as { grantsConsent: Record<string, string[]> }
      expect(Object.values(grantsConsent).flat()).toEqual([BOTS])
      expect(grantsConsent.crewApi).toEqual([BOTS])
    })

    it('lists a tool still taken back beside the approved ones', () => {
      const other = 'turns.unattended.bots:grep'
      render(wrap(<AppDetailUnattendedTools {...APP} approved={[BOTS]} revoked={[other]} />))
      expect(screen.getByRole('button', { name: 'Make its Bots ask again' })).toBeEnabled()
      expect(screen.getByRole('button', { name: 'Let its Bots skip asking' })).toBeEnabled()
      expect(asks()).toHaveTextContent('grep')
      expect(bots()).not.toHaveTextContent('grep')
    })

    it('says an approval that failed may not have happened', async () => {
      stubAppConfirm(true)
      answer = () => new Response(JSON.stringify({ error: 'the gateway is busy' }), { status: 500, headers: { 'Content-Type': 'application/json' } })
      render(wrap(<AppDetailUnattendedTools {...APP} approved={[CHATS]} revoked={[BOTS]} />))
      fireEvent.click(screen.getByRole('button'))
      expect(await screen.findByText(/Could not confirm your approval\. Its Bots may still ask you before they use these tools\. .*busy/)).toBeInTheDocument()
      expect(screen.queryByText(/without asking\. /)).toBeNull()
    })

    it('a declined approval sends nothing', async () => {
      const ask = stubAppConfirm(false)
      render(wrap(<AppDetailUnattendedTools {...APP} approved={[CHATS]} revoked={[BOTS]} />))
      fireEvent.click(screen.getByRole('button'))
      await waitFor(() => expect(ask).toHaveBeenCalled())
      expect(posts).toEqual([])
    })

    it('only takes back while the App is off', () => {
      const { unmount } = render(wrap(<AppDetailUnattendedTools {...APP} enabled={false} approved={[CHATS, BOTS]} />))
      expect(screen.getByRole('button', { name: 'Make its Bots ask again' })).toBeEnabled()
      unmount()
      render(wrap(<AppDetailUnattendedTools {...APP} enabled={false} approved={[CHATS]} revoked={[BOTS]} />))
      expect(screen.getByRole('button')).toBeDisabled()
      expect(screen.getByRole('button')).toHaveAccessibleDescription('Enable the app to turn these on.')
    })
  })

  it('says nothing is in effect while the App is off, and only then', () => {
    const off = 'This app is off, so none of this is in effect now.'
    const { rerender } = render(wrap(<AppDetailUnattendedTools {...APP} approved={[CHATS, BOTS]} />))
    expect(screen.queryByText(off)).toBeNull()
    expect(screen.getByText(/Tools run without asking only while/)).toBeInTheDocument()
    rerender(wrap(<AppDetailUnattendedTools {...APP} enabled={false} approved={[CHATS, BOTS]} />))
    expect(screen.getByText(off)).toBeInTheDocument()
    expect(screen.queryByText(/Tools run without asking only while/)).toBeNull()
  })

  describe('naming the Bots the App made', () => {
    const names = () => screen.getByTestId('own-bot-names')
    const card = (ownBots?: string[] | null, more: object = { approved: [CHATS, BOTS] }) => render(wrap(<AppDetailUnattendedTools {...APP} ownBots={ownBots} {...more} />))

    it('names them, says whose they are and that later ones are included', () => {
      card(['Scout', 'Night Writer'])
      expect(names()).toHaveTextContent('Ledger Lens made these Bots. They are not yours. Any Bot it makes later is included too.')
      expect([...names().querySelectorAll('li')].map(li => li.textContent)).toEqual(['Scout', 'Night Writer'])
    })

    it('names them beside what was taken back, once', () => {
      card(['Scout'], { approved: [BOTS], revoked: ['turns.unattended.bots:grep'] })
      expect(screen.getAllByTestId('own-bot-names')).toHaveLength(1)
      card(['Scout'], { revoked: [BOTS] })
      expect(screen.getAllByTestId('own-bot-names')).toHaveLength(2)
    })

    it('folds the rest behind a button that says how many', () => {
      card(['A1', 'A2', 'A3', 'A4', 'A5', 'A6', 'A7'])
      expect(names()).not.toHaveTextContent('A6')
      const more = screen.getByRole('button', { name: '2 more' })
      expect(more).toHaveAttribute('aria-expanded', 'false')
      fireEvent.click(more)
      expect(names()).toHaveTextContent('A7')
      fireEvent.click(screen.getByRole('button', { name: 'Show less' }))
      expect(names()).not.toHaveTextContent('A6')
    })

    it('says it has made none, and that later ones are included', () => {
      card([])
      expect(names()).toHaveTextContent(/^Ledger Lens has made no Bots yet\. Any Bot it makes later is included\.$/)
    })

    it('says they could not be read, never that there are none', () => {
      card(null)
      expect(names()).toHaveTextContent('Could not read which Bots Ledger Lens made. All of them are included, and any it makes later.')
      expect(names()).not.toHaveTextContent('no Bots')
    })

    it('says nothing to a reader the gateway sent no names, or with no part for Bots', () => {
      card(undefined)
      expect(screen.queryByTestId('own-bot-names')).toBeNull()
      card(['Scout'], { approved: [CHATS] })
      expect(screen.queryByTestId('own-bot-names')).toBeNull()
    })

    it('shows a name as plain text, cut to one line', () => {
      const name = '<b>Your Bots</b> ' + 'x'.repeat(300)
      card([name])
      const chip = names().querySelector('li')!
      expect(chip.textContent).toBe(name)
      expect(chip.querySelector('b')).toBeNull()
      expect(chip).toHaveClass('truncate')
      expect(chip).toHaveAttribute('title', name)
    })

    it('names them before the owner allows it again', async () => {
      const ask = stubAppConfirm(false)
      card(['A1', 'A2', 'A3', 'A4', 'A5', 'A6'], { revoked: [BOTS] })
      fireEvent.click(screen.getByRole('button', { name: 'Let its Bots skip asking' }))
      await waitFor(() => expect(ask).toHaveBeenCalled())
      expect(confirmText(ask.mock.calls[0][0])).toMatch(/They are not yours\.[^]*A1, A2, A3, A4, A5,? and 1 more/)
    })
  })
})
