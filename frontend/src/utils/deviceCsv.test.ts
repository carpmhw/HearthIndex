import { describe, expect, it } from 'vitest'
import { deviceCsv, type CsvDevice } from './deviceCsv'

function device(fields: Partial<CsvDevice>): CsvDevice {
  return { id: 1, name: 'NAS', type_name: 'NAS', location: '書房', status: 'active', power_supply: 'mains', is_physical: true, ...fields }
}

// 去掉 BOM 與欄名後的資料列
function rows(devices: CsvDevice[]): string[] {
  return deviceCsv(devices).slice(1).split('\r\n').slice(1, -1)
}

describe('deviceCsv', () => {
  it('以 UTF-8 BOM 開頭，欄名固定六欄，沒有資料時只有欄名', () => {
    expect(deviceCsv([])).toBe('\uFEFF設備 ID,名稱,類型,位置,狀態,供電方式\r\n')
  })

  it('依傳入順序輸出，狀態與供電用介面文字，缺少的位置留空', () => {
    expect(
      rows([
        device({ id: 9, name: 'B', status: 'idle', power_supply: 'ups' }),
        device({ id: 3, name: 'A', location: null, power_supply: 'unknown' }),
      ]),
    ).toEqual(['9,B,NAS,書房,閒置,UPS', '3,A,NAS,,使用中,不詳'])
  })

  it('非實體設備的供電標示為跟隨宿主，不寫成不詳', () => {
    expect(rows([device({ power_supply: 'unknown', is_physical: false })])).toEqual(['1,NAS,NAS,書房,使用中,跟隨宿主'])
  })

  it('含逗號、引號或換行的值加上引號，內部引號重複', () => {
    expect(deviceCsv([device({ name: 'A,"B"', location: '一樓\n客廳' })])).toContain('1,"A,""B""",NAS,"一樓\n客廳",使用中,市電\r\n')
  })

  it.each(['=1+1', '+1', '-1', '@SUM(A1)', '\t=1', '\r=1'])('以 %j 開頭的值前面加單引號，試算表不會當成公式', (name) => {
    const text = deviceCsv([device({ name })])
    expect(text).toContain(name.startsWith('\r') ? `1,"'${name}",` : `1,'${name},`)
  })

  it('公式字元不在開頭時保持原樣', () => {
    expect(rows([device({ name: 'VM-01=備援' })])).toEqual(['1,VM-01=備援,NAS,書房,使用中,市電'])
  })
})
