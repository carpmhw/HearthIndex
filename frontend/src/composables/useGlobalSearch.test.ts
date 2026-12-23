import { afterEach, expect, test, vi } from 'vitest'
import { useGlobalSearch } from './useGlobalSearch'
import type { Schemas } from '../api/client'

afterEach(() => vi.useRealTimers())

test('輸入延遲 250ms，清空後不查詢', async () => {
  vi.useFakeTimers()
  const request = vi.fn(async () => ({ groups: [] }))
  const search = useGlobalSearch(request)
  search.query.value = 'a'
  await vi.advanceTimersByTimeAsync(249)
  expect(request).not.toHaveBeenCalled()
  search.query.value = '  '
  await vi.advanceTimersByTimeAsync(300)
  expect(request).not.toHaveBeenCalled()
  search.query.value = ' b '
  await vi.advanceTimersByTimeAsync(250)
  expect(request).toHaveBeenCalledWith('b')
})

test.each(['舊成功', '舊失敗'])('%s 回應不影響新結果，關閉後清空並還原焦點', async (mode) => {
  vi.useFakeTimers()
  let resolve!: (value: Schemas['SearchOut']) => void
  let reject!: (error: Error) => void
  const old = new Promise<Schemas['SearchOut']>((yes, no) => { resolve = yes; reject = no })
  const search = useGlobalSearch(vi.fn().mockReturnValueOnce(old).mockResolvedValue({ groups: [] }))
  search.query.value = 'one'
  await vi.advanceTimersByTimeAsync(250)
  search.query.value = 'two'
  await vi.advanceTimersByTimeAsync(250)
  if (mode === '舊成功') resolve({ groups: [{ kind: 'device', total: 1, items: [] }] })
  else reject(new Error('old'))
  await old.catch(() => {})
  expect(search.groups.value).toEqual([])
  expect(search.error.value).toBe('')
  const focus = vi.fn()
  search.reset({ focus })
  expect(search.query.value).toBe('')
  expect(focus).toHaveBeenCalledOnce()
})
