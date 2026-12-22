import { act, render } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { type PressArm, usePressArm } from '../components/pressArm'

let arm: PressArm | null = null

function Card() {
  arm = usePressArm({ ms: 400 })
  return <div ref={arm.ref} />
}

describe('usePressArm', () => {
  beforeEach(() => {
    vi.useFakeTimers()
    arm = null
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.restoreAllMocks()
  })

  it('starts its time over when the window moved with no resize, so the press does not commit', () => {
    render(<Card />)
    act(() => { vi.advanceTimersByTime(400) })
    expect(arm?.ready()).toBe(true)
    // The window lands on another display at the same size: no resize event.
    vi.spyOn(window, 'screenX', 'get').mockReturnValue(1920)
    let pressed = true
    act(() => { pressed = arm?.ready() ?? true })
    expect(pressed).toBe(false)
    act(() => { vi.advanceTimersByTime(400) })
    expect(arm?.ready()).toBe(true)
  })
})
