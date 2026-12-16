import { weekday } from './catalog'

export function inTimetableWeek(row, week) {
  return row.weekFrom <= week && row.weekTo >= week
    && (row.parity === '每周' || row.parity === (week % 2 ? '单周' : '双周'))
    && !row.excludedWeeks?.includes(week)
}

export const periodLabel = period => Number(period) === 0 ? '早自习' : `第 ${period} 节`
export const slotTime = row => weekday(row.day) + periodLabel(row.period)
export const lessonLabel = row => [row.subject, row.teacher, row.room].join(' · ')
