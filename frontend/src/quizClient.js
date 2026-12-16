import { api, fetchMedia, restoreSession } from './client.js'

function query(path, params = {}, signal) {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    for (const item of Array.isArray(value) ? value : [value]) {
      if (item != null && item !== '') search.append(key, item)
    }
  }
  return api('/quiz/bank/' + path + '?' + search, { signal })
}

const post = (path, body) => api('/quiz/' + path, { method:'POST', body })
export const fetchQuizFacets = (params, signal) => query('facets', params, signal)
export const searchQuizBank = (params, signal) => query('questions', params, signal)
export const assembleQuizPaper = body => post('assemble', body)
export const swapBankQuestion = body => post('bank/swap', body)
export const generateQuestionVariant = (question, instruction) => post('variant', { question, instruction })
export const enrichQuestion = question => post('enrich', { question })
export const fetchQuizImage = (asset, signal) => fetchMedia('/quiz/media/images/' + encodeURIComponent(asset), signal)

export function fromQuizPaper(file, { subject, strategy, referenceGrade, title, enrichMissing }) {
  const body = new FormData()
  body.append('file', file)
  body.append('strategy', strategy)
  if (subject) body.append('subject', subject)
  if (referenceGrade) body.append('grade', referenceGrade)
  if (title.trim()) body.append('paperTitle', title.trim())
  body.append('enrichMissing', String(enrichMissing))
  return post('from-paper', body)
}

export async function uploadQuizImage(file) {
  const body = new FormData()
  body.append('file', file)
  return (await post('media/upload', body)).asset
}

function downloadName(header, paper, student) {
  const encoded = header.match(/filename\*\s*=\s*UTF-8''([^;]+)/i)?.[1]
  let name = header.match(/filename\s*=\s*"?([^";]+)/i)?.[1]
  if (encoded) {
    try { name = decodeURIComponent(encoded) }
    catch { name = '' }
  }
  if (!name) name = (paper.title || '试卷') + (student ? '（学生版）' : '（教师答案解析版）')
  return name.trim().replace(/[<>:"/\\|?*\x00-\x1f]/g, '-').replace(/\.docx$/i, '') + '.docx'
}

export async function exportFormalQuizPaper(paper, studentVersion, includeStemInTeacher = true) {
  // client 的二进制接口只支持 GET，正式卷需要 POST 并读取响应头中的中文文件名。
  const token = sessionStorage.getItem('lessoncraft-session')
  const response = await fetch('/api/quiz/paper/export', {
    method:'POST',
    headers:{ 'Content-Type':'application/json', ...(token && { Authorization:'Bearer ' + token }) },
    body:JSON.stringify({ paper, studentVersion, includeStemInTeacher }),
  })
  if (!response.ok) {
    if (response.status === 401) await restoreSession()
    const error = await response.json().catch(() => ({}))
    throw new Error(error.message || error.detail || '试卷导出失败，请重试')
  }
  const link = document.createElement('a')
  link.download = downloadName(response.headers.get('Content-Disposition') || '', paper, studentVersion)
  link.href = URL.createObjectURL(await response.blob())
  link.click()
  setTimeout(() => URL.revokeObjectURL(link.href), 1000)
}
