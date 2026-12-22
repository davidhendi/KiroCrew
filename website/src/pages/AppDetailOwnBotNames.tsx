/**
 * Which Bots an approval for an App's own Bots covers, under the approval notice and in
 * the page's tools card: the Bots the App made (`crewApiGrant.ownBots`, sent to the owner
 * alone), and that one it makes later is covered too, since the gateway reads the roster
 * on every call. The App chose the names, so they show as plain text, each cut to one
 * line. A roster that could not be read says so and never reads as "no Bots".
 */
import { useState } from 'react'
import { fmtList } from '../i18n/format'
import { i18nT } from '../i18n/t'

/** The names shown before the rest fold behind a button. */
const SHOWN = 5

function sentence(names: string[] | null, label: string): string {
  return i18nT(names === null ? 'pages.appDetailPage.own_bots_made_unreadable' : names.length === 0 ? 'pages.appDetailPage.own_bots_made_none' : 'pages.appDetailPage.own_bots_made', { name: label })
}

/** The same words for a confirmation, which takes text: the first names and how many more. */
export function ownBotNamesText(names: string[] | null | undefined, label: string): string {
  if (names === undefined) return ''
  const shown = (names ?? []).slice(0, SHOWN)
  const more = (names ?? []).length - shown.length
  const list = fmtList(more > 0 ? [...shown, i18nT('app.n_more', { count: more })] : shown)
  return list ? `${sentence(names, label)}\n${list}` : sentence(names, label)
}

export default function AppDetailOwnBotNames({ names, label }: {
  /** Null when the roster could not be read; absent for anyone but the owner. */
  names?: string[] | null
  /** The App's name as the page shows it. */
  label: string
}) {
  const [open, setOpen] = useState(false)
  if (names === undefined) return null
  const all = names ?? []
  const folded = Math.max(0, all.length - SHOWN)
  return (
    <div className="text-[13px] text-text" data-testid="own-bot-names">
      <div>{sentence(names, label)}</div>
      {all.length > 0 && (
        <ul className="mt-1 flex flex-wrap items-center gap-1">
          {(open ? all : all.slice(0, SHOWN)).map((name, i) => (
            <li key={i} title={name} className="max-w-[14rem] truncate rounded border border-border bg-bg-elevated px-1.5 py-0.5 text-[12px]">
              <bdi>{name}</bdi>
            </li>
          ))}
          {folded > 0 && (
            <li>
              <button type="button" aria-expanded={open} onClick={() => setOpen(v => !v)} className="cursor-pointer rounded px-1 py-0.5 text-[12px] text-accent hover:underline">
                {open ? i18nT('app.show_less') : i18nT('app.n_more', { count: folded })}
              </button>
            </li>
          )}
        </ul>
      )}
    </div>
  )
}
