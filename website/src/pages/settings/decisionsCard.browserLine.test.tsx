/**
 * What the card says about the browser's two switches before and after the main one is
 * turned on, and about a switch whose earlier grant lapsed. Both come from the gateway's
 * own reading of the record: `test/test_decisions_browser_sends.py` holds that reading
 * against what the gate then sends, for every record, address and model.
 */
import { describe, it, expect } from 'vitest'
import { cleanup, screen, waitFor } from '@testing-library/react'

import type { DecisionsConsentData } from '../../api/client'
import {
  consentOf,
  decisionsSwitch,
  openPoint,
  pointRow,
  pointsOf,
  renderSection,
  SCOPE_SWITCH,
  stubGateway,
  stubHostedProvider,
} from '../../test/decisionsCardTestUtils'
import { namedCeiling } from '../../test/namedCeiling'
import table from '../../test/fixtures/decisionsGateTable.json'
import en from '../../i18n/locales/en.manual.json'
import { browserEgressLine, judgeLaneNote, readDecisions } from './decisionsPreview'
// Loaded up front for the reason decisionsCard.scopes.test.tsx gives: no case waits on a
// cold lazy chunk.
import './DecisionsPointPanel'
import './DecisionsProviderPicker'

/** Ceiling for the card's reads to land and, for a panel, its lazy boundary to resolve. */
const CARD_DRAWS = namedCeiling('CARD_DRAWS', 5000)

const COPY = en.pages.developer.featurePreviewsTab as Record<string, string>
const HOSTED = 'https://api.typesafe.ai/v1/systemone'
const LOCAL = 'http://127.0.0.1:8102/v1/systemone'
const SAGEMAKER = 'sagemaker://decisions?region=us-west-2'
const BOOLS = [true, false]
const SHARES = [0, 50, 100]

/** The card's one view of a consent answer and a share of sessions. */
const viewOf = (body: unknown, share = 100) => readDecisions(body, { decisions: { bucket: share } })

/** The gateway's answer for one record, address and model (`consent.browser_sends`). */
function answer(
  enabled: boolean,
  browser: boolean,
  images: boolean | null,
  address: string,
  takesImages: boolean,
  moved = false,
): DecisionsConsentData {
  const permits = enabled && !moved
  const sagemaker = address === SAGEMAKER
  const granted = sagemaker ? images === true && permits : images !== false
  return consentOf(enabled, {
    endpoint: enabled ? (moved ? 'https://other.example/v1/systemone' : address) : '',
    configured_endpoint: address,
    permits,
    browser,
    browser_images: images ?? !(sagemaker && enabled && !moved),
    browser_sends: { outlines: browser, screenshots: browser && takesImages && granted },
  })
}

/** Which sentence is right for what goes, spelled out rather than read from the card. */
function expected(data: DecisionsConsentData, share: number): string {
  if (share === 0) return 'unsampled'
  const { outlines, screenshots } = data.browser_sends ?? { outlines: false, screenshots: false }
  const verb = data.enabled ? 'agree' : 'start'
  if (!outlines) return data.permits ? 'off' : `${verb}_none`
  if (!data.permits) return screenshots ? `${verb}_both` : `${verb}_outlines`
  if (screenshots) return 'on_both'
  return data.browser_images ? 'on_no_images' : 'on_outlines'
}

const CASES = [HOSTED, LOCAL, SAGEMAKER].flatMap(address =>
  BOOLS.flatMap(enabled =>
    BOOLS.flatMap(moved =>
      BOOLS.flatMap(browser =>
        [null, true, false].flatMap(images =>
          (address === LOCAL ? [false] : BOOLS).flatMap(takesImages =>
            SHARES.map(share => ({ address, enabled, moved, browser, images, takesImages, share })),
          ),
        ),
      ),
    ),
  ),
).filter(c => c.enabled || !c.moved)

describe('the line about the browser switches, for every record, address, model and share', () => {
  it.each(CASES)('$address enabled=$enabled moved=$moved browser=$browser images=$images takes=$takesImages share=$share', c => {
    const data = answer(c.enabled, c.browser, c.images, c.address, c.takesImages, c.moved)
    expect(browserEgressLine(viewOf(data, c.share))).toBe(expected(data, c.share))
  })

  it.each(SHARES)('is empty when the administrator refuses the model, at a share of %s', share => {
    expect(browserEgressLine(viewOf(consentOf(true, { permits: false, withdrawn: true }), share))).toBeNull()
  })

  it('is empty when the gateway does not say what goes', () => {
    expect(browserEgressLine(viewOf(consentOf(true, { browser_sends: undefined })))).toBeNull()
  })
})

/** The sentence behind each note about the small model. */
const NOTE_COPY = {
  decisions_off: 'decisions_judge_lane_note',
  chosen_on: 'decisions_judge_lane_note_on',
  automatic_on: 'decisions_judge_lane_note_auto_on',
  blocked: 'decisions_judge_lane_note_blocked',
} as const

/** What each sentence says is sent, `[outlines, screenshots]`: as things are, and once the
 *  reader does what the card says (turns Decisions on, or off and on after a move). */
const SAYS: Record<string, { now?: boolean[]; turned_on?: boolean[] }> = {
  start_both: { now: [false, false], turned_on: [true, true] },
  start_outlines: { now: [false, false], turned_on: [true, false] },
  start_none: { now: [false, false], turned_on: [false, false] },
  agree_both: { now: [false, false], turned_on: [true, true] },
  agree_outlines: { now: [false, false], turned_on: [true, false] },
  agree_none: { now: [false, false], turned_on: [false, false] },
  on_both: { now: [true, true] },
  on_outlines: { now: [true, false] },
  on_no_images: { now: [true, false] },
  off: { now: [false, false] },
  unsampled: { now: [false, false], turned_on: [false, false] },
  none: { now: [false, false], turned_on: [false, false] },
}

describe('each sentence says what the gate does (test_decisions_gate_table.py writes the table)', () => {
  it.each(table.browser.map(row => ({ ...row, name: JSON.stringify([row.share, row.body]) })))('the browser line: $name', row => {
    const line = browserEgressLine(viewOf(row.body, row.share)) ?? 'none'
    expect({ now: row.now, turned_on: row.turned_on }).toMatchObject(SAYS[line])
    expect(line === 'none').toBe(row.body.withdrawn)
    expect(line === 'unsampled').toBe(row.share === 0 && !row.body.withdrawn)
  })

  it('meets every sentence in the table', () => {
    const met = new Set(table.browser.map(row => browserEgressLine(viewOf(row.body, row.share)) ?? 'none'))
    expect([...met].sort()).toEqual(Object.keys(SAYS).sort())
  })

  it.each(table.judge.map(row => ({ ...row, name: JSON.stringify([row.provider, row.share, row.granted, row.row, row.body]) })))('the note about the small model: $name', row => {
    const view = viewOf(row.body)
    const note = judgeLaneNote(row.row, row.provider, view.endpointMoved || view.withdrawn, view.enabled)
    // Drawn exactly while the small model judges, or no reader learns who does.
    expect(note !== null).toBe(row.now.own === 'llm')
    if (note !== null && note !== 'blocked' && row.provider === 'auto') expect([row.now.none, row.both_on.own, row.both_on.none]).toEqual([null, 'jev', 'jev'])
    if (note !== null && note !== 'blocked' && row.provider === 'llm') {
      expect(row.now.none).toBe(row.body.enabled && row.granted ? 'llm' : null)
      expect([row.both_on.own, row.both_on.none]).toEqual(['llm', 'llm'])
    }
  })

  it.each(table.recipients.map(row => ({ ...row, name: JSON.stringify([row.scope, row.provider, row.share, row.granted, row.row, row.body]) })))('who gets the text: $name', row => {
    const view = viewOf(row.body)
    const blocked = view.endpointMoved || view.withdrawn
    const note = row.scope === 'nudge_evidence' ? judgeLaneNote(row.row, row.provider ?? '', blocked, view.enabled) : null
    const said = note === null ? null : COPY[NOTE_COPY[note]]
    // The switch's own first sentence, in the variant the chosen judge draws.
    const first = COPY[`decisions_${row.scope}_desc${row.provider === 'llm' ? '_small' : ''}`]
    const named = first.startsWith('Sends the decision model ') ? 'decision_model' : first.includes('to your current model provider') ? 'session_provider' : ''
    expect(named).not.toBe('')
    if (row.recipient !== null) expect(row.recipient).toBe(said === null ? 'decision_model' : 'session_provider')
    if (said !== null) expect(row.recipient).toBe('session_provider')
    // A switch that reads off, or is not drawn, while a loop's text goes: a line says so.
    const drawn = view.enabled && !blocked
    if (row.recipient !== null && !(drawn && row.granted)) {
      const lines = [said, drawn && row.provider === 'llm' ? COPY.decisions_nudge_evidence_own_small : null].filter(Boolean).join(' ')
      expect(lines).toMatch(/with its own (wake or quiet )?conditions sends/)
      // While the address moved or the model is refused, "For now" says it can change.
      if (!blocked) expect(lines).toContain('until it stops or drops them')
      if (drawn) expect(lines).toMatch(/even while this is off|While this is off, .* sends this to your current model provider/)
      else expect(lines).toContain('sends what it reads to your current model provider')
    }
    // Where the page draws the switch, what it says of turning it on.
    if (!view.enabled || blocked) return
    // At a share of 0% nobody gets it yet; the sentence must still name who will.
    const later = row.recipient_turned_on ?? table.recipients.find(other =>
      other.share === 100 && other.scope === row.scope && other.provider === row.provider && other.granted === row.granted &&
      JSON.stringify(other.body) === JSON.stringify(row.body))?.recipient_turned_on
    expect(later).toBe(named)
    // With the small model chosen, title, sentence and note name one destination, never two;
    // the other one stands in its own block, about a later change.
    if (row.provider === 'llm') {
      expect(`${COPY.decisions_nudge_evidence_small} ${first} ${said ?? ''}`).not.toContain('decision model')
      expect(row.recipient === null || row.recipient === named).toBe(true)
    }
    // With Decisions on, the note names nothing that is on already.
    if (view.enabled && said !== null) expect(said).not.toContain('Decisions')
    // The small model's switch is about the loops the gate asks it for, and no others.
    if (row.provider === 'llm') {
      expect(COPY.decisions_nudge_evidence_small).toContain('loops without conditions')
      expect(first).toContain('with no wake or quiet conditions of its own')
    }
  })

  /** What the reader has in front of them when they say yes, sentence by sentence. */
  const textOf = (row: (typeof table.later)[number]): string[] => {
    if (row.switch === 'main') return [row.given.address === 'internet' ? COPY.decisions_egress : COPY.decisions_egress_local]
    const small = row.given.judge === 'llm' ? '_small' : ''
    return [`decisions_${row.switch}${small}`, `decisions_${row.switch}_desc${small}`, ...(row.switch === 'nudge_evidence' ? [`decisions_nudge_evidence_later${small}`] : [])].map(key => COPY[key] ?? '')
  }
  /** Who a sentence names, and for which loops: all of them unless it says which. */
  const namedIn = (text: string): string[] => {
    const who = [
      // The screenshot switch names every address that takes them, this machine's included.
      ...(/the decision model|hosted, on your own SageMaker endpoint or at an address you set/.test(text) ? ['decision_model', 'decision_model_here'] : []),
      ...(/to the model server at the address below, on this machine/.test(text) ? ['decision_model_here'] : []),
      ...(text.includes('your current model provider') ? ['session_provider'] : []),
    ]
    const loops = /with no wake or quiet conditions of its own|without conditions/.test(text) ? ['none'] : ['none', 'own', 'any']
    return who.flatMap(name => loops.map(loop => `${loop} ${name}`))
  }

  // The stored yes holds no recipient and most settings are read live, so a later change can
  // send the text to someone else with no new question. Each of them stands in the text.
  it.each(table.later.map(row => ({ ...row, name: JSON.stringify([row.switch, row.given]) })))('a yes names everyone it can reach later: $name', row => {
    const named = new Set(textOf(row).flatMap(namedIn))
    // The browser's yes outlives Decisions being turned off; the main switch asks again then.
    expect(row.recipients.map(([loops, who]) => `${loops} ${who}`).filter(one => !named.has(one))).toEqual([])
  })

  it('meets both recipients in the table', () => {
    expect(new Set(table.recipients.map(row => row.recipient))).toEqual(new Set(['decision_model', 'session_provider', null]))
  })

  it('meets every note, and a row that is off beside each lane', () => {
    const notes = table.judge.map(row => {
      const view = viewOf(row.body)
      return judgeLaneNote(row.row, row.provider, view.endpointMoved || view.withdrawn, view.enabled)
    })
    expect(new Set(notes)).toEqual(new Set(['decisions_off', 'automatic_on', 'chosen_on', 'blocked', null]))
    expect(new Set(table.judge.filter(row => row.row.status === 'off').map(row => row.row.lane))).toEqual(new Set(['jev', 'llm']))
  })
})

/** The sentence each answer draws, word for word. */
const START_BOTH = "Turning this on also starts sending outlines and screenshots of the agent's browser tab. You can turn each off below afterwards."
const START_OUTLINES = "Turning this on also starts sending outlines of the agent's browser tab. You can turn that off below afterwards."

describe('the card draws that line under the note', () => {
  it.each([
    ['off, both', answer(false, true, null, HOSTED, true), START_BOTH],
    ['off, a recorded no to screenshots', answer(false, true, false, HOSTED, true), START_OUTLINES],
    ['off, a SageMaker endpoint', answer(false, true, null, SAGEMAKER, true), START_OUTLINES],
    ['off, a recorded no to outlines', answer(false, false, null, HOSTED, true), COPY.decisions_egress_start_none],
    ['on, a recorded no to outlines', answer(true, false, null, HOSTED, true), COPY.decisions_egress_browser_off],
    ['moved, both', answer(true, true, null, HOSTED, true, true), COPY.decisions_egress_agree_both],
    ['moved, a SageMaker endpoint', answer(true, true, null, SAGEMAKER, true, true), COPY.decisions_egress_agree_outlines],
    ['moved, a recorded no to outlines', answer(true, false, null, HOSTED, true, true), COPY.decisions_egress_agree_none],
    ['on, both', answer(true, true, null, HOSTED, true), COPY.decisions_egress_on_both],
    ['on, no screenshots', answer(true, true, false, HOSTED, true), COPY.decisions_egress_on_outlines],
    ['on, a model that reads no images', answer(true, true, null, LOCAL, false), COPY.decisions_egress_on_no_images],
  ])('%s', async (_name, data, line) => {
    cleanup()
    stubGateway(data)
    stubHostedProvider({ configured_endpoint: data.configured_endpoint, loopback: data.configured_endpoint === LOCAL })
    renderSection()
    const drawn = await screen.findByTestId('decisions-browser-line', {}, CARD_DRAWS)
    await waitFor(() => expect(drawn.textContent).toBe(line), CARD_DRAWS)
  })

  it('draws none when the gateway does not say what goes', async () => {
    cleanup()
    stubGateway(consentOf(false, { browser_sends: undefined }))
    renderSection()
    await screen.findByText(COPY.decisions_egress, {}, CARD_DRAWS)
    expect(screen.queryByTestId('decisions-browser-line')).toBeNull()
  })

  it.each([
    ['both', answer(true, true, null, HOSTED, true, true), COPY.decisions_egress_agree_both],
    ['outlines alone', answer(true, true, false, HOSTED, true, true), COPY.decisions_egress_agree_outlines],
    ['outlines alone, a model that reads no images', answer(true, true, null, LOCAL, false, true), COPY.decisions_egress_agree_outlines],
    ['neither', answer(true, false, null, HOSTED, true, true), COPY.decisions_egress_agree_none],
  ])('after the address moved, says so and how to agree under the switch: %s', async (_name, data, line) => {
    cleanup()
    stubGateway(data)
    stubHostedProvider({ configured_endpoint: data.configured_endpoint, loopback: data.configured_endpoint === LOCAL })
    renderSection()
    const moved = await screen.findByTestId('decisions-endpoint-moved', {}, CARD_DRAWS)
    expect(moved.textContent).toBe(COPY.decisions_endpoint_moved)
    expect(screen.getAllByText(COPY.decisions_endpoint_moved)).toHaveLength(1)
    // The warning, then what agreeing starts, then the note, now with its condition.
    const note = moved.nextElementSibling
    expect(note?.id).toBe('decisions-egress-note')
    const egress = data.configured_endpoint === LOCAL ? COPY.decisions_egress_local : COPY.decisions_egress
    await waitFor(() => expect(note?.textContent).toBe(`${line}${COPY.decisions_egress_after_agreeing}${egress}`), CARD_DRAWS)
    // The switch reads on, is free to be turned off, and is described by both.
    expect(decisionsSwitch().getAttribute('aria-checked')).toBe('true')
    expect(decisionsSwitch().getAttribute('aria-disabled')).not.toBe('true')
    expect(decisionsSwitch().getAttribute('aria-describedby')?.split(' ')).toEqual([moved.id, note?.id])
    // The warning says how to agree, so no line repeats it.
    expect(COPY.decisions_endpoint_moved).toContain('Turn this off and on again to agree to the new address.')
    expect(line).not.toContain('off and on again')
    expect(line).toContain('gree')
  })

  it.each([
    ['off', answer(false, true, null, HOSTED, true), ''],
    ['on', answer(true, true, null, HOSTED, true), ''],
    ['on, for a model on this machine', answer(true, true, null, LOCAL, false), ''],
    ['on for another address', answer(true, true, null, HOSTED, true, true), COPY.decisions_egress_after_agreeing],
  ])('at a share of 0%% says that nothing is sent, before the note: %s', async (_name, data, moved) => {
    cleanup()
    stubGateway(data, { decisions: { bucket: 0 } })
    stubHostedProvider({ configured_endpoint: data.configured_endpoint, loopback: data.configured_endpoint === LOCAL })
    renderSection()
    const line = await screen.findByTestId('decisions-browser-line', {}, CARD_DRAWS)
    const note = line.closest('p')
    const egress = data.configured_endpoint === LOCAL ? COPY.decisions_egress_local : COPY.decisions_egress
    await waitFor(() => expect(note?.textContent).toBe(`${COPY.decisions_egress_unsampled}${moved}${egress}`), CARD_DRAWS)
    // It names the block that holds the share by the block's own words.
    expect(COPY.decisions_egress_unsampled).toContain(`in ${COPY.decisions_global} below`)
    expect(decisionsSwitch().getAttribute('aria-describedby')).toContain(note?.id)
  })

  it('draws no warning and no condition while consent stands, or with Decisions off', async () => {
    for (const data of [answer(true, true, null, HOSTED, true), answer(false, true, null, HOSTED, true)]) {
      cleanup()
      stubGateway(data)
      stubHostedProvider()
      renderSection()
      await screen.findByTestId('decisions-browser-line', {}, CARD_DRAWS)
      expect(screen.queryByTestId('decisions-endpoint-moved')).toBeNull()
      expect(screen.queryByTestId('decisions-after-agreeing')).toBeNull()
    }
  })

  it('draws none while no model is chosen', async () => {
    cleanup()
    stubGateway(consentOf(false, { configured_endpoint: 'none' }))
    stubHostedProvider({ active: 'none', configured_endpoint: 'none' })
    renderSection()
    await screen.findByText(COPY.decisions_no_model_note, {}, CARD_DRAWS)
    expect(screen.queryByTestId('decisions-browser-line')).toBeNull()
  })
})

const PANEL: Record<string, string> = {
  memory_text: 'Which recalled memories reach the prompt',
  nudge_evidence: 'Quiet check-ins: wake or skip',
}

async function openSwitch(point: string, scope: string) {
  await waitFor(() => expect(pointRow(point)).toBeInTheDocument(), CARD_DRAWS)
  openPoint(point)
  return screen.findByRole('switch', { name: SCOPE_SWITCH[scope] }, CARD_DRAWS)
}

describe('a switch whose earlier grant lapsed says why it is off', () => {
  it.each(Object.keys(PANEL))('%s, on its own panel alone', async scope => {
    cleanup()
    stubGateway(consentOf(true, { lapsed_scopes: [scope] }))
    renderSection()
    const toggle = await openSwitch(PANEL[scope], scope)
    expect(toggle.getAttribute('aria-checked')).toBe('false')
    expect(screen.getByTestId('decisions-scope-lapsed').textContent).toBe(COPY[`decisions_scope_lapsed_${scope}`])
    const other = scope === 'memory_text' ? 'nudge_evidence' : 'memory_text'
    await openSwitch(PANEL[other], other)
    expect(screen.queryByTestId('decisions-scope-lapsed')).toBeNull()
  })

  it('says nothing to an owner who never turned it on, or who has turned it on again', async () => {
    for (const data of [consentOf(true), consentOf(true, { memory_text: true, lapsed_scopes: ['memory_text'] })]) {
      cleanup()
      stubGateway(data)
      renderSection()
      await openSwitch(PANEL.memory_text, 'memory_text')
      expect(screen.queryByTestId('decisions-scope-lapsed')).toBeNull()
    }
  })
})

describe('the screenshot switch agrees with the line when the model reads no images', () => {
  it.each([
    ['a model that reads none', answer(true, true, null, LOCAL, false), true],
    ['a model that reads them', answer(true, true, null, HOSTED, true), false],
    ['a recorded no', answer(true, true, false, LOCAL, false), false],
  ])('%s', async (_name, data, said) => {
    cleanup()
    stubGateway(data)
    renderSection()
    await openSwitch('Browser steps: pick and check', 'browser')
    const line = screen.queryByTestId('decisions-browser-images-no-effect')
    expect(line?.textContent ?? null).toBe(said ? COPY.decisions_browser_images_no_effect : null)
    const toggle = screen.getByRole('switch', { name: SCOPE_SWITCH.browser_images })
    expect(toggle.getAttribute('aria-checked')).toBe(String(data.browser_images))
  })
})

describe('the browser and recalled-memory switches keep the run check in their tip', () => {
  it.each([
    ['browser', 'Browser steps: pick and check', 'decisions_browser_hint'],
    ['memory_text', PANEL.memory_text, 'decisions_memory_text_hint'],
  ])('%s', async (scope, point, hint) => {
    cleanup()
    stubGateway(consentOf(true))
    renderSection()
    const toggle = await openSwitch(point, scope)
    const tip = toggle.closest('[data-setting-label]')?.querySelector('[data-settings-hint] button')
    expect(tip?.getAttribute('title')).toBe(COPY[hint])
    expect(COPY[hint]).toContain('browser.task_judge')
    const description = document.getElementById(toggle.getAttribute('aria-describedby') ?? '')?.textContent ?? ''
    expect(description).not.toContain('browser.task_judge')
  })

  it('opens each tip with what the run check is for', () => {
    for (const hint of ['decisions_browser_hint', 'decisions_memory_text_hint']) {
      expect(COPY[hint].startsWith('After a Fast mode run, the decision model can check whether the goal was met')).toBe(true)
    }
  })
})

describe('each switch that sends free text says it in three blocks', () => {
  it.each([
    ['browser', 'Browser steps: pick and check', 'decisions_browser_desc', 'decisions_browser_desc_limits', 'decisions_browser_desc_fast'],
    ['compaction', 'Which tool calls a compaction would keep (measured only)', 'decisions_compaction_desc', 'decisions_text_limits'],
    ['memory_text', PANEL.memory_text, 'decisions_memory_text_desc', 'decisions_text_limits'],
    ['nudge_evidence', PANEL.nudge_evidence, 'decisions_nudge_evidence_desc', 'decisions_text_limits', 'decisions_nudge_evidence_later', 'decisions_nudge_evidence_read', 'decisions_nudge_evidence_loop'],
  ])('%s: what is sent, what can still go, what happens to a key', async (scope, point, sent, limits, ...more: string[]) => {
    cleanup()
    stubGateway(consentOf(true))
    renderSection()
    const toggle = await openSwitch(point, scope)
    const description = document.getElementById(toggle.getAttribute('aria-describedby') ?? '')
    const blocks = [...(description?.querySelectorAll('span.block') ?? [])].map(b => b.textContent ?? '')
    const said = (key: string) => COPY[key].split('{{productName}}').join('Kiro Crew')
    expect(blocks).toEqual([said(sent), ...more.map(said), said(limits), said('decisions_text_keys')])
  })

  it('says what is sent first, then the default, then Fast mode in a block of its own', () => {
    expect(COPY.decisions_browser_desc_fast.startsWith('In Fast mode, ')).toBe(true)
    const text = COPY.decisions_browser_desc
    expect(text.startsWith('Sends the decision model')).toBe(true)
    expect(text.endsWith('On by default once a decision model is on. Turn it off and the browser works exactly as before.')).toBe(true)
  })
})

/** `gate.judge_lane`: the owner's pick, or on Automatic the decision model once armed. */
const judgeLane = (provider: string, armed: boolean) =>
  provider === 'llm' ? 'llm' : provider === 'jev' || armed ? 'jev' : 'llm'

describe('the note about the small model follows the rule that picks the lane', () => {
  const RECORDS = ['auto', 'llm', 'jev'].flatMap(provider =>
    BOOLS.flatMap(enabled => BOOLS.flatMap(granted => (enabled ? BOOLS : [false]).map(moved => ({ provider, enabled, granted: enabled && granted, moved })))),
  )
  it.each(RECORDS)('$provider enabled=$enabled granted=$granted moved=$moved', ({ provider, enabled, granted, moved }) => {
    const lane = judgeLane(provider, enabled && !moved && granted)
    const note = judgeLaneNote({ lane, status: 'active' }, provider, moved, enabled)
    expect(judgeLaneNote({ lane, status: 'off' }, provider, moved, enabled)).toBeNull()
    // Turning both switches on moves the lane exactly where the note says it does.
    const moves = lane === 'llm' && !moved && judgeLane(provider, true) === 'jev'
    expect(note).toBe(lane !== 'llm' ? null : moved ? 'blocked' : !enabled ? 'decisions_off' : moves ? 'automatic_on' : 'chosen_on')
  })

  it.each([
    ['auto', false, [], 'decisions_judge_lane_note_auto_on'],
    ['auto', false, ['nudge_evidence'], 'decisions_judge_lane_note_auto_on'],
    ['auto', true, [], null],
    ['llm', false, ['nudge_evidence'], 'decisions_judge_lane_note_on'],
    ['llm', true, [], 'decisions_judge_lane_note_on'],
    ['jev', false, ['nudge_evidence'], null],
  ])('%s, switch on: %s, lapsed: %s', async (provider, granted, lapsed_scopes, key) => {
    cleanup()
    stubGateway(
      consentOf(true, { nudge_evidence: granted, lapsed_scopes, points: pointsOf(true, false, false, provider, granted) }),
      { decisions: { bucket: 100, nudge_wake: { provider } } },
    )
    renderSection()
    await waitFor(() => expect(pointRow(PANEL.nudge_evidence)).toBeInTheDocument(), CARD_DRAWS)
    openPoint(PANEL.nudge_evidence)
    await screen.findByRole('switch', { name: provider === 'llm' ? COPY.decisions_nudge_evidence_small : SCOPE_SWITCH.nudge_evidence }, CARD_DRAWS)
    const note = screen.queryByTestId('decisions-judge-lane-note')
    expect(note?.textContent ?? null).toBe(key === null ? null : COPY[key])
    expect(screen.queryByTestId('decisions-scope-lapsed') !== null).toBe(lapsed_scopes.length > 0)
  })
})
