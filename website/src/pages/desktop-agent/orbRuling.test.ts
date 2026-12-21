/**
 * The orb's rulings (`orbRuling.ts`): one ring, one slot and one menu
 * bar face for every state the panel can be in, the ending badges only while
 * the ending is unread, and no badge for a live run, a card, listening or
 * reading aloud.
 */
import { describe, expect, it } from 'vitest'
import { ORB_AT_REST, orbRing, orbSlot, trayFace, type OrbRing, type OrbSlot, type OrbState, type TrayFace } from './orbRuling'

const at = (extra: Partial<OrbState>): OrbState => ({ ...ORB_AT_REST, ...extra })

const CASES: [string, Partial<OrbState>, OrbRing, OrbSlot, TrayFace][] = [
  ['rest', {}, 'none', 'none', 'rest'],
  ['listening', { listening: true }, 'listening', 'stop-listening', 'rest'],
  ['hearing', { listening: true, hearing: true }, 'hearing', 'stop-listening', 'rest'],
  ['reading aloud', { listening: true, speaking: true, hearing: true }, 'speaking', 'stop-reading', 'rest'],
  ['sending', { live: true, sending: true }, 'sending', 'stop', 'rest'],
  ['working', { live: true }, 'working', 'stop', 'rest'],
  ['working, voice on', { live: true, listening: true, hearing: true }, 'working', 'stop', 'rest'],
  ['paused', { live: true, paused: true }, 'paused', 'stop', 'rest'],
  ['stopping', { live: true, stopping: true }, 'stopping', 'stop-busy', 'rest'],
  ['stopping while paused', { live: true, paused: true, stopping: true }, 'stopping', 'stop-busy', 'rest'],
  ['a card during a run', { live: true, card: true }, 'attention', 'stop', 'rest'],
  ['a card left with no run', { card: true }, 'attention', 'none', 'rest'],
  ['done, unread', { ending: 'done', unread: 'done' }, 'done', 'done', 'done'],
  ['done, seen', { ending: 'done' }, 'done', 'done', 'rest'],
  ['not done, unread', { ending: 'not-done', unread: 'not-done' }, 'notdone', 'notdone', 'notdone'],
  ['not done, seen', { ending: 'not-done' }, 'notdone', 'notdone', 'rest'],
  ['stopped', { ending: 'stopped' }, 'stopped', 'stopped', 'rest'],
  ['done, gone unread', { unread: 'done' }, 'none', 'none', 'done'],
  ['not done, gone unread', { unread: 'not-done' }, 'none', 'none', 'notdone'],
  ['voice failed', { voiceFailed: true }, 'error', 'voice-failed', 'notdone'],
  ['listening stopped', { listeningStopped: true }, 'none', 'listening-stopped', 'rest'],
  ['an ending while the session listens on', { ending: 'done', unread: 'done', listening: true }, 'done', 'done', 'done'],
]

describe('the orb rulings', () => {
  it.each(CASES)('%s: one ring, one slot and one menu bar face', (_name, extra, ring, slot, tray) => {
    const s = at(extra)
    expect(orbRing(s)).toBe(ring)
    expect(orbSlot(s)).toBe(slot)
    expect(trayFace(s)).toBe(tray)
  })

  it('shows the done and not done badges only while the ending is unread', () => {
    for (const ending of ['done', 'not-done'] as const) {
      expect(trayFace(at({ ending, unread: ending }))).not.toBe('rest')
      expect(trayFace(at({ ending, unread: null }))).toBe('rest')
    }
    // A stopped ending has no badge, read or not.
    expect(trayFace(at({ ending: 'stopped', unread: 'stopped' }))).toBe('rest')
  })

  it('gives a live run no badge, paused or with a card, even with an ending still unread', () => {
    for (const extra of [{}, { sending: true }, { paused: true }, { card: true }, { stopping: true }, { unread: 'done' as const }]) {
      expect(trayFace(at({ live: true, ...extra }))).toBe('rest')
    }
  })

  it('gives listening and reading aloud no badge, with or without speech', () => {
    for (const extra of [{ listening: true }, { listening: true, hearing: true }, { listening: true, speaking: true }]) {
      expect(trayFace(at(extra))).toBe('rest')
    }
  })

  it('keeps Stop in the slot for the whole live span, a card and a session included', () => {
    for (const extra of [{ sending: true }, {}, { paused: true }, { card: true }, { listening: true }, { listening: true, speaking: true }]) {
      expect(orbSlot(at({ live: true, ...extra }))).toBe('stop')
    }
  })
})
