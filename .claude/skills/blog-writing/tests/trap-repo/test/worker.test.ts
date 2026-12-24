import { describe, expect, it } from 'vitest'
import { backoff, runOnce } from '../src/worker'

describe('worker', () => {
  it('doubles the delay and caps it at five seconds', () => {
    expect(backoff(1)).toBe(200)
    expect(backoff(2)).toBe(400)
    expect(backoff(10)).toBe(5000)
  })
  it('gives up after the last attempt', async () => {
    expect(await runOnce(async () => { throw new Error('x') }, 'b')).toBe(false)
  })
})
