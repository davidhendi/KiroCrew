/**
 * Only `|` separates the choices of an `[OPTIONS:]` marker; a comma is label text.
 *
 * An agent often writes one choice as a short sentence ("Updated it, check the
 * install"), and a split at its comma would show two pills, the second lower-case.
 */
import { describe, it, expect } from 'vitest'
import { parseOptions } from '../app-sdk/protocol'

describe('the option separator', () => {
  it.each([
    ['Did it work?\n\n[OPTIONS: Updated it, check the install]', ['Updated it, check the install']],
    ['Pick [OPTIONS: Merge, Rebase, Hold]', ['Merge, Rebase, Hold']],
    ['[OPTION: Yes, reset to main]', ['Yes, reset to main']],
  ])('keeps a comma inside one choice when the marker has no pipe: %j', (raw, options) => {
    expect(parseOptions(raw).options).toEqual(options)
  })

  it.each([
    ['[OPTIONS: Merge | Rebase | Hold]', ['Merge', 'Rebase', 'Hold']],
    ['[OPTIONS: Yes, proceed | No, wait]', ['Yes, proceed', 'No, wait']],
    ['[OPTIONS: Rebase, then merge |]', ['Rebase, then merge']],
  ])('still splits on a pipe: %j', (raw, options) => {
    expect(parseOptions(raw).options).toEqual(options)
  })

  it('removes the marker from the text it renders', () => {
    expect(parseOptions('Did it work?\n\n[OPTIONS: Updated it, check the install]').text).toBe('Did it work?')
  })
})
