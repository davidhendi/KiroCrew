/**
 * The app detail page's "Tools without asking" card: the tools the owner
 * approved for this App's Crew API turns to run unattended (`permissions.crewApi`
 * entries `turns.unattended:<tool>`), and those approved for work it gives its own Bots
 * (`turns.unattended.bots:<tool>`, `apps/crew_api_grant.py`), under a heading each, since
 * one tool can be approved for both. Read from the App row's `crewApiGrant`, so a tool an
 * update added that still waits for the owner is not here: the page's approval notice
 * offers it. Shown only for an installed App with at least one such tool.
 *
 * The Bots' part has a button that takes it back and leaves the rest of the App alone
 * (`ownBotsUnattendedRevoke` on the owner-only enable route). It stays taken back, listed
 * here and never in the notice, until the owner allows it again, which asks first and
 * then approves only those entries. On a disabled App that route would also switch the
 * App on, so there it can only be taken back.
 *
 * The card states the approval and when it applies; it does not claim the tools are
 * running now. Whether a listed call runs unasked is decided on every call by the
 * gateway (`dashboard/crew_api_unattended.py`), from more than this page can see. While
 * the App is off, none does, and the card says so.
 */
import { useId, useState } from 'react'
import { api } from '../api/client'
import { UNATTENDED_PREFIX, crewApiScopeLine, unattendedAction, unattendedTool } from '../components/appstore/crewApiScopes'
import { OWN_BOTS_PREFIX } from '../components/appstore/stagedGrants'
import AppDetailOwnBotNames, { ownBotNamesText } from './AppDetailOwnBotNames'
import ErrorNotice from '../components/ErrorNotice'
import { Btn, Card, CardTitle } from '../components/ui'
import { i18nT } from '../i18n/t'
import { askAppConfirm } from '../lib/appConfirm'

/** The approved unattended entries among *approved*, in their order, each once. */
export function approvedUnattended(approved: unknown): string[] {
  if (!Array.isArray(approved)) return []
  const out: string[] = []
  for (const entry of approved) {
    if (typeof entry === 'string' && unattendedTool(entry) && !out.includes(entry)) out.push(entry)
  }
  return out
}

function ToolRows({ entries }: { entries: string[] }) {
  return (
    <ul className="mt-1 flex flex-col gap-1">
      {entries.map(unattendedTool).map(tool => (
        <li key={tool} className="flex flex-wrap items-baseline gap-x-2 gap-y-0.5 text-text">
          <span className="min-w-0 [overflow-wrap:anywhere]">{unattendedAction(tool)}</span>
          <code className="max-w-full break-all bg-bg-elevated border border-border px-1.5 py-0.5 rounded text-[11px] text-muted">{tool}</code>
        </li>
      ))}
    </ul>
  )
}

export default function AppDetailUnattendedTools({ appName, label, enabled, approved, revoked, ownBots, onChanged }: {
  appName: string
  /** The App's name as the page shows it. */
  label: string
  enabled: boolean
  approved?: unknown
  /** The own Bots' entries the owner took back. */
  revoked?: unknown
  /** The Bots the App made (`AppDetailOwnBotNames`). */
  ownBots?: string[] | null
  onChanged?: () => void
}) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const enableFirstId = useId()
  const entries = approvedUnattended(approved)
  const chats = entries.filter(e => e.startsWith(UNATTENDED_PREFIX))
  const bots = entries.filter(e => e.startsWith(OWN_BOTS_PREFIX))
  const takenBack = approvedUnattended(revoked).filter(e => e.startsWith(OWN_BOTS_PREFIX))
  if (entries.length === 0 && takenBack.length === 0) return null

  const change = async (send: () => Promise<unknown>, failed: string) => {
    setBusy(true)
    setError('')
    try {
      await send()
      onChanged?.()
    } catch (e) {
      setError(i18nT(failed, { error: e instanceof Error ? e.message : String(e) }))
    } finally {
      setBusy(false)
    }
  }
  const allowAgain = async () => {
    const yes = await askAppConfirm({
      title: i18nT('pages.appDetailPage.own_bots_allow'),
      body: [
        i18nT('pages.appDetailPage.grants_reconsent_notice_own_bots', { name: label }),
        takenBack.map(entry => crewApiScopeLine(entry)).join('\n'),
        ownBotNamesText(ownBots, label),
      ].filter(Boolean).join('\n\n'),
      confirmLabel: i18nT('pages.appDetailPage.own_bots_allow'),
      danger: false,
      primary: true,
    })
    if (yes) await change(() => api.enableApp(appName, false, { api: [], events: [], crewApi: takenBack }), 'pages.appDetailPage.own_bots_allow_failed')
  }

  const chatsHeading = i18nT('pages.appDetailPage.unattended_chats')
  const botsHeading = i18nT('pages.appDetailPage.unattended_bots')
  const madeBots = <div className="mt-2"><AppDetailOwnBotNames names={ownBots} label={label} /></div>
  const asksHeading = i18nT('pages.appDetailPage.own_bots_ask_first')
  return (
    <Card data-testid="app-unattended-tools">
      <CardTitle>{i18nT('pages.appDetailPage.unattended_title')}</CardTitle>
      {!enabled && entries.length > 0 && <p className="mt-2 text-[13px] text-text">{i18nT('pages.appDetailPage.unattended_app_off')}</p>}
      <div className="mt-2 flex flex-col gap-3 text-[13px]" data-testid="app-unattended-tools-list">
        {chats.length > 0 && (
          <section aria-label={chatsHeading}>
            <h4 className="font-medium text-text">{chatsHeading}</h4>
            <ToolRows entries={chats} />
          </section>
        )}
        {bots.length > 0 && (
          <section aria-label={botsHeading}>
            <h4 className="font-medium text-text">{botsHeading}</h4>
            <ToolRows entries={bots} />
            {madeBots}
            <Btn className="mt-2" disabled={busy} onClick={() => void change(() => api.revokeOwnBotsUnattended(appName), 'pages.appDetailPage.own_bots_take_back_failed')}>
              {i18nT('pages.appDetailPage.own_bots_take_back')}
            </Btn>
          </section>
        )}
        {takenBack.length > 0 && (
          <section aria-label={asksHeading}>
            <h4 className="font-medium text-text">{asksHeading}</h4>
            <p className="mt-1 text-text" role="status">{i18nT('pages.appDetailPage.own_bots_taken_back')}</p>
            <ToolRows entries={takenBack} />
            {bots.length === 0 && madeBots}
            <Btn className="mt-2" disabled={busy || !enabled} aria-describedby={enabled ? undefined : enableFirstId} onClick={() => void allowAgain()}>
              {i18nT('pages.appDetailPage.own_bots_allow')}
            </Btn>
            {!enabled && <div id={enableFirstId} className="mt-1 text-[12px] text-muted">{i18nT('pages.appDetailPage.agent_tool_enable_app_first')}</div>}
          </section>
        )}
        {error && <ErrorNotice message={error} variant="inline" askAgent />}
      </div>
      {enabled && entries.length > 0 && <p className="mt-3 text-[12px] text-muted">{i18nT('pages.appDetailPage.unattended_stop')}</p>}
    </Card>
  )
}
