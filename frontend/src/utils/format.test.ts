import { describe, expect, it } from 'vitest'
import { formatPurchaseDate, isoDateToTimestamp, networkSyntax, portLabel, portText, timestampToIsoDate } from './format'

describe('formatPurchaseDate', () => {
  it('只知道年份時只顯示年', () => {
    expect(formatPurchaseDate('2019-01-01', 'year')).toBe('2019 年')
  })

  it('精確到月時不顯示日', () => {
    expect(formatPurchaseDate('2022-08-01', 'month')).toBe('2022 年 8 月')
  })

  it('精確到日時完整顯示', () => {
    expect(formatPurchaseDate('2023-03-05', 'day')).toBe('2023 年 3 月 5 日')
  })

  it('不詳或沒有日期時顯示不詳', () => {
    expect(formatPurchaseDate(null, 'unknown')).toBe('不詳')
    expect(formatPurchaseDate('2023-03-05', 'unknown')).toBe('不詳')
  })
})

describe('日期與時間戳互轉', () => {
  it('來回轉換不會跨日', () => {
    expect(timestampToIsoDate(isoDateToTimestamp('2024-02-29'))).toBe('2024-02-29')
  })

  it('空值保持空值', () => {
    expect(isoDateToTimestamp(null)).toBeNull()
    expect(timestampToIsoDate(null)).toBeNull()
  })
})

describe('describeDays', () => {
  it('依正負與零描述剩餘天數', async () => {
    const { describeDays } = await import('./format')
    expect(describeDays(14)).toBe('剩 14 天')
    expect(describeDays(0)).toBe('今天到期')
    expect(describeDays(-3)).toBe('已過期 3 天')
  })
})

describe('連接埠文字', () => {
  const base = { id: 1, purpose: null, host_port: null, container_port: null, transport: 'unspecified', app_protocol: 'unspecified', notes: null } as const

  it('只有主機埠', () => {
    expect(portText({ ...base, host_port: 3000 })).toBe('3000')
  })

  it('主機埠對應容器埠並標示傳輸協定', () => {
    expect(portText({ ...base, host_port: 2222, container_port: 22, transport: 'tcp' })).toBe('2222→22/TCP')
  })

  it('純容器埠', () => {
    expect(portText({ ...base, container_port: 9100, transport: 'udp' })).toBe('容器 9100/UDP')
  })

  it('有用途時加在前面', () => {
    expect(portLabel({ ...base, purpose: '管理', host_port: 8080, transport: 'tcp' })).toBe('管理 8080/TCP')
    expect(portLabel({ ...base, host_port: 8080 })).toBe('8080')
  })
})

describe('網路模式寫法', () => {
  it('未指定不推定為 Bridge', () => {
    expect(networkSyntax(null, null, null)).toBeNull()
  })

  it('共用模式區分 service: 與 container:', () => {
    expect(networkSyntax('service', null, 'gluetun')).toBe('network_mode: service:gluetun')
    expect(networkSyntax('container', null, 'gluetun')).toBe('network_mode: container:gluetun')
  })

  it('自訂網路顯示名稱，其他模式照原名', () => {
    expect(networkSyntax('custom', 'proxy', null)).toBe('networks: [proxy]')
    expect(networkSyntax('host', null, null)).toBe('network_mode: host')
  })
})
