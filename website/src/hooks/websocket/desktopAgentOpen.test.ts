/**
 * The `desktop_agent_open` frame as the dashboard reads it: only a whole
 * request reaches a listener, and a frame with no listener does nothing.
 */
import { describe, expect, it, vi } from 'vitest'
import { handleDesktopAgentOpenFrame, listenDesktopAgentOpen, readDesktopAgentOpen } from './desktopAgentOpen'

const FRAME = { id: 'open-1', kind: 'session', target: 'fix-login', expires_at: 5000 }
const REQUEST = { id: 'open-1', kind: 'session', target: 'fix-login', expiresAt: 5000 }

describe('readDesktopAgentOpen', () => {
  it('reads the id, kind, target and end and nothing else', () => {
    expect(readDesktopAgentOpen({ ...FRAME, extra: 1 })).toEqual(REQUEST)
    expect(readDesktopAgentOpen({ ...FRAME, kind: 'location', target: '/settings/agent' })?.kind).toBe('location')
  })

  it('drops a frame with a missing or wrong field', () => {
    expect(readDesktopAgentOpen(null)).toBeNull()
    expect(readDesktopAgentOpen('open')).toBeNull()
    expect(readDesktopAgentOpen({ ...FRAME, id: '' })).toBeNull()
    expect(readDesktopAgentOpen({ ...FRAME, id: 7 })).toBeNull()
    expect(readDesktopAgentOpen({ ...FRAME, target: '' })).toBeNull()
    expect(readDesktopAgentOpen({ ...FRAME, kind: 'file' })).toBeNull()
    expect(readDesktopAgentOpen({ ...FRAME, expires_at: undefined })).toBeNull()
  })
})

describe('handleDesktopAgentOpenFrame', () => {
  it('hands a whole request to each listener until it unsubscribes', () => {
    const heard = vi.fn()
    const stop = listenDesktopAgentOpen(heard)
    handleDesktopAgentOpenFrame(FRAME)
    handleDesktopAgentOpenFrame({ ...FRAME, kind: 'file' })
    stop()
    handleDesktopAgentOpenFrame(FRAME)
    expect(heard).toHaveBeenCalledTimes(1)
    expect(heard).toHaveBeenCalledWith(REQUEST)
  })

  it('does nothing without a listener', () => {
    expect(() => handleDesktopAgentOpenFrame(FRAME)).not.toThrow()
  })
})
