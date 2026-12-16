import { ref } from 'vue'
import MarkdownIt from 'markdown-it'
import inlineText from 'markdown-it/lib/rules_inline/text.mjs'
import katex from 'katex'

export const user = ref(null)
export const mode = ref({ mode: 'offline', model: '' })
export const toast = ref('')
let timer
let token = sessionStorage.getItem('lessoncraft-session') || ''
const md = new MarkdownIt({ html: false, breaks: true })
// Markdown 默认会把 § 连同前面的正文一起读走，留给行内公式规则判断。
md.inline.ruler.at('text', (state, silent) => {
  const start = state.pos
  if (!inlineText(state, true)) return false
  const section = state.src.slice(start, state.pos).indexOf('§')
  if (section >= 0) state.pos = start + section
  if (!silent) state.pending += state.src.slice(start, state.pos)
  return state.pos > start
})

const formulas = [
  [/^\$\$([\s\S]+?)\$\$/, true],
  [/^\\\[([\s\S]+?)\\\]/, true],
  [/^\\\(([^\n]+?)\\\)/, false],
  [/^\$(?!\s)((?:\\\$|[^$\n])+?)(?<!\s)\$(?!\d)/, false],
  [/^§([^§\n]+)§/, false],
]
md.inline.ruler.before('escape', 'math', (state, silent) => {
  const marker = state.src[state.pos]
  if (!'$\\§'.includes(marker)) return false
  const source = state.src.slice(state.pos, state.posMax)
  for (const [pattern, display] of formulas) {
    const match = source.match(pattern)
    if (!match) continue
    const value = match[1].trim()
    if (!value || value.includes('`')) return false
    if (marker === '§') {
      const math = /[=^<>±×÷]|\\[a-zA-Z]+|[a-zA-Z0-9]\s*[_+*/-]\s*[a-zA-Z0-9{]/.test(value)
      if (!math || /[\u4e00-\u9fff]/.test(value)) return false
    }
    if (!silent) {
      const token = state.push('math', '', 0)
      token.content = value
      token.block = display
    }
    state.pos += match[0].length
    return true
  }
  return false
})
md.renderer.rules.math = (tokens, i) => katex.renderToString(tokens[i].content, {
  displayMode: tokens[i].block, throwOnError: false, trust: false,
})
export const markdown = (value) => md.render(value || '')

export function notify(message) {
  toast.value = message
  clearTimeout(timer)
  timer = setTimeout(() => { toast.value = '' }, 4200)
}

async function request(path, options = {}) {
  const { body, method = 'GET', signal } = options
  const headers = token ? { Authorization: 'Bearer ' + token } : {}
  if (body && !(body instanceof FormData)) headers['Content-Type'] = 'application/json'
  const response = await fetch('/api' + path, { headers, method, signal, body: body instanceof FormData ? body : body && JSON.stringify(body) })
  if (!response.ok) {
    const error = await response.json().catch(() => ({}))
    if (response.status === 401 && path !== '/session') {
      clearSession()
      notify(error.message || '请重新登录')
    }
    throw Object.assign(new Error(error.message || error.detail || `服务暂时不可用（${response.status}）`), { status: response.status })
  }
  return response
}

export async function api(path, options) {
  const response = await request(path, options)
  if (!response.headers.get('content-type')?.includes('json')) return null
  return response.json()
}

export async function login(username, password) {
  const result = await api('/session', { method: 'POST', body: { username, password } })
  token = result.token
  user.value = result.user
  sessionStorage.setItem('lessoncraft-session', token)
}

function clearSession() {
  token = ''
  user.value = null
  sessionStorage.removeItem('lessoncraft-session')
}

export async function restoreSession() {
  if (!token) return
  try { user.value = await api('/session') }
  catch { clearSession() }
}

export async function logout() {
  try { await api('/session', { method: 'DELETE' }) }
  finally { clearSession() }
}

export async function health() {
  try { mode.value = (await api('/health')).ai } catch { mode.value = { mode: 'offline' } }
}

export async function extract(file) {
  const body = new FormData()
  body.append('file', file)
  return (await api('/extract', { method: 'POST', body })).content
}

export async function exportFile(format, body) {
  const response = await request('/export/' + format, { method: 'POST', body })
  await saveFile(response, body.title || '课工坊工作台', format)
}

export async function fetchMedia(path, signal) {
  return (await request(path, {signal})).blob()
}

export async function downloadMedia(path, title, format) {
  await saveFile(await request(path), title, format)
}

export async function exportQuiz(body) {
  const response = await request('/quiz/export', {method:'POST', body})
  await saveFile(response, body.title + (body.studentVersion ? ' · 练习' : ' · 教师用稿'), 'docx')
}

export async function importTemplate(kind, title) {
  await saveFile(await request(`/imports/${kind}/template`), title + '导入模板', 'xlsx')
}

export async function uploadSlideImage(file) {
  const body = new FormData()
  body.append('file', file)
  return (await api('/slides/upload-image', { method: 'POST', body })).asset
}

async function saveFile(response, filename, format) {
  const href = URL.createObjectURL(await response.blob())
  const a = document.createElement('a')
  a.href = href
  a.download = filename.replace(/[<>:"/\\|?*]/g, '-') + '.' + format
  a.click()
  setTimeout(() => URL.revokeObjectURL(href), 1000)
}

export async function streamChat(id, body, signal, onDelta, onStage) {
  const response = await request(`/chats/chat/${id}`, { method: 'POST', body, signal })
  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let pending = ''
  try {
    while (true) {
      const {done, value} = await reader.read()
      if (done) throw new Error('对话连接已结束，请重试')
      pending += decoder.decode(value, {stream: true})
      const items = pending.split('\n\n')
      pending = items.pop()
      for (const item of items) {
        if (!item.startsWith('data: ')) continue
        const event = JSON.parse(item.slice(6))
        if (event.error) throw new Error(event.error)
        if (event.stage) onStage?.(event)
        if (event.delta || event.replace) onDelta(event.delta, event.replace, event.school)
        if (event.done) return event
      }
    }
  } finally {
    await reader.cancel().catch(() => {})
  }
}
