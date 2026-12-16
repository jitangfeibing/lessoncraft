<script setup>
import { computed, nextTick, onMounted, onUnmounted, ref, watch } from 'vue'
import { ArrowUp, ArrowUpRight, BookOpen, Brain, Check, ChevronRight, Copy, Clock3, FileText, FolderOpen, Globe, MessageSquare, Paperclip, Plus, RefreshCw, Sparkles, Square, Trash2, X } from 'lucide-vue-next'
import ChatKnowledge from './ChatKnowledge.vue'
import SchoolPreviewCard from './SchoolPreviewCard.vue'
import { chatExamples, shortcuts, starter } from './catalog'
import { api, extract, markdown, mode, notify, streamChat } from './client'

const emit = defineEmits(['navigate'])
const history = ref([])
const active = ref(crypto.randomUUID())
const messages = ref([])
const input = ref('')
const attachment = ref(null)
const reusePicture = ref(true)
const filePicker = ref(null)
const box = ref(null)
const historyOpen = ref(false)
const uploading = ref(false)
const loading = ref(false)
const deciding = ref(false)
const deleting = ref(false)
const busy = computed(() => loading.value || deciding.value || deleting.value)
const filter = ref('')
const model = computed(() => mode.value.models?.[0])
const capabilities = computed(() => mode.value.chatCapabilities || {})
const thinkingChoice = ref()
const webChoice = ref()
const knowledgeOpen = ref(false)
const library = ref(null)
const thinking = computed(() => capabilities.value.thinking && (thinkingChoice.value ?? capabilities.value.defaultThinking))
const webSearch = computed(() => !library.value && capabilities.value.webSearch && (webChoice.value ?? capabilities.value.defaultWebSearch))
const stage = ref('')
const copied = ref(null)
let copyTimer
let followBottom = true
let editSeq = 0
let controller
let uploadSeq = 0
let historySeq = 0
let retryId

watch([input, attachment, reusePicture, library, webSearch, thinking], () => {
  editSeq++
  retryId = undefined
}, { flush: 'sync' })

const filtered = computed(() => history.value.filter(row => row.title.includes(filter.value)))
const current = computed(() => history.value.find(row => row.id === active.value))
const previousPicture = computed(() => current.value?.imageFileName)
const studentEdit = computed(() => current.value?.studentEdit)
const schoolSubmission = computed(() => current.value?.schoolSubmission)
const activeDraft = computed(() => studentEdit.value || schoolSubmission.value)
const regeneration = computed(() => {
  const reply = messages.value.at(-1)
  if (!reply || reply.role !== 'assistant' || reply.previewCard || reply.school) return
  if (reply.stopped) return reply.retryBody
  if (activeDraft.value) return
  const options = current.value?.regenerate
  const question = messages.value.at(-2)
  if (!options || question?.role !== 'user' || current.value.knowledgeUnavailable) return
  return {
    ...options, regenerateOf: options.requestId, prompt: question.content,
    attachment: question.attachment, fileName: question.fileName, knowledge: current.value.knowledge ?? null,
  }
})

async function copyAnswer(message) {
  try {
    await navigator.clipboard.writeText(message.content)
    clearTimeout(copyTimer)
    copied.value = message
    copyTimer = setTimeout(() => { copied.value = null }, 1800)
  } catch {
    notify('无法访问剪贴板，请选中回答内容手动复制。')
  }
}

function legacyPreview(draft) {
  return {
    draftId: draft.id, title: draft.title || '学生档案修改', status: 'pending',
    statusLabel: '待确认', hint: '请核对上方预览后确认', legacy: true,
  }
}

function chatMessages(row) {
  const list = [...row.messages]
  const draft = row.studentEdit || row.schoolSubmission
  const last = list.at(-1)
  if (draft && last?.role === 'assistant' && !last.previewCard) {
    list[list.length - 1] = { ...last, previewCard: legacyPreview(draft) }
  }
  return list
}

async function refresh() {
  const seq = ++historySeq
  const before = history.value
  try {
    const rows = await api('/chats/chat')
    if (seq !== historySeq) return
    // 加载期间若本地已提交新回合，旧列表不能覆盖刚收到的卡片。
    if (before !== history.value) return refresh()
    history.value = rows
  } catch (error) {
    if (seq === historySeq) notify(error.message)
  }
}
function updateHistory(row) {
  history.value = [row, ...history.value.filter(item => item.id !== row.id)]
}
onMounted(refresh)
onUnmounted(() => {
  uploadSeq++
  historySeq++
  clearTimeout(copyTimer)
  controller?.abort()
})

function clearAttachment() {
  uploadSeq++
  uploading.value = false
  attachment.value = null
}
function openChat(row) {
  if (busy.value) return
  clearAttachment()
  retryId = undefined
  active.value = row?.id ?? crypto.randomUUID()
  messages.value = row ? chatMessages(row) : []
  input.value = ''
  reusePicture.value = true
  library.value = row?.knowledge || null
  knowledgeOpen.value = false
  if (row?.knowledgeUnavailable) notify('此会话的资料已删除或不可访问，请重新选择')
  historyOpen.value = false
  scroll(true)
}
function documentChanged(id, document) {
  if (library.value?.documentId === id) {
    if (document && document.published) library.value.label = document.fileName
    else library.value = null
  }
  refresh()
}
async function decideChange(action) {
  const draft = activeDraft.value
  if (busy.value || !draft) return
  const id = active.value
  deciding.value = true
  try {
    const change = schoolSubmission.value ? '/submission' : '/student-edit'
    const row = await api('/chats/chat/' + id + change, {
      method: 'POST',
      body: { draftId: draft.id, action },
    })
    if (active.value !== id) return
    messages.value = [...row.messages]
    updateHistory(row)
    scroll()
  } catch (error) {
    notify(error.message)
    if (error.status === 409) {
      await refresh()
      if (current.value) messages.value = chatMessages(current.value)
    }
  } finally {
    deciding.value = false
  }
}
async function remove(row) {
  if (busy.value) return
  deleting.value = true
  if (row.id === active.value && uploading.value) clearAttachment()
  try {
    await api(`/chats/chat/${row.id}`, { method: 'DELETE' })
    history.value = history.value.filter(item => item.id !== row.id)
  } catch (error) {
    notify(error.message)
    return
  } finally { deleting.value = false }
  if (row.id === active.value) openChat()
}
function trackScroll() {
  const { scrollHeight, scrollTop, clientHeight } = box.value
  followBottom = scrollHeight - scrollTop - clientHeight <= 80
}
async function scroll(force = false) {
  if (force) followBottom = true
  await nextTick()
  if (box.value && followBottom) box.value.scrollTop = box.value.scrollHeight
}
async function attach(event) {
  const file = event.target.files[0]
  event.target.value = ''
  if (!file || busy.value || library.value) return
  clearAttachment()
  if (file.size > 10 * 1024 * 1024) return notify('请选择 10 MB 以内的文件')
  const id = active.value
  const seq = uploadSeq
  const isCurrent = () => active.value === id && seq === uploadSeq
  uploading.value = true
  try {
    const imageType = ['image/png','image/jpeg','image/webp','image/gif'].includes(file.type)
    if (imageType && mode.value.mode === 'model') {
      if (!model.value?.vision) return notify('当前模型不支持图片，可以上传文本资料')
      if (file.size > 5 * 1024 * 1024) return notify('图片请控制在 5 MB 内')
      const image = await new Promise((resolve, reject) => {
        const reader = new FileReader()
        reader.onload = () => resolve(reader.result)
        reader.onerror = reject
        reader.readAsDataURL(file)
      })
      if (isCurrent()) attachment.value = { name: file.name, image }
    } else {
      const text = await extract(file)
      if (isCurrent()) attachment.value = { name: file.name, text }
    }
  } catch (error) {
    if (isCurrent()) notify(error.message || '读取附件失败')
  } finally {
    if (isCurrent()) uploading.value = false
  }
}
async function send(example, repeat) {
  const prompt = (repeat?.prompt || example || input.value).trim()
  if (busy.value || uploading.value || !prompt) return
  const id = active.value
  const file = attachment.value
  const body = repeat ? { ...repeat, requestId: crypto.randomUUID() } : {
    requestId: (!example && retryId) || crypto.randomUUID(),
    prompt, attachment: file?.text, image: file?.image, fileName: file?.name,
    reuseImage: !file && !library.value && !webSearch.value && !!model.value?.vision && reusePicture.value && !!previousPicture.value,
    modelId: model.value?.id, thinking: thinking.value, webSearch: webSearch.value,
    knowledge: library.value,
  }
  const original = repeat && messages.value.pop()
  if (!repeat) {
    messages.value.push({ role: 'user', content: prompt, fileName: file?.name, attachment: file?.text })
    input.value = ''
    attachment.value = null
  }
  const sentAt = editSeq
  messages.value.push({ role: 'assistant', content: '' })
  const reply = messages.value.at(-1)
  stage.value = body.knowledge ? '正在检索教学资料' : body.webSearch ? '正在联网检索公开资料'
    : body.thinking ? '正在深度思考' : '正在生成回答'
  loading.value = true
  controller = new AbortController()
  scroll(true)
  try {
    const done = await streamChat(id, body, controller.signal, (delta, replace, school) => {
      if (school) reply.school = true
      reply.content = replace ? delta : reply.content + delta
      scroll()
    }, event => {
      if (event.stage === 'school') reply.school = true
      if (!reply.content && event.label) stage.value = event.label
    })
    const pending = done.status === 'needs_confirmation'
    const draft = pending && (done.studentEdit || done.schoolSubmission)
    const oldId = activeDraft.value?.id
    if (oldId && oldId !== done.previewCard?.draftId) {
      const old = messages.value.find(item => item.previewCard?.draftId === oldId)
      if (old) old.previewCard = { ...old.previewCard, status: 'expired', statusLabel: '已过期', hint: '' }
    }
    reply.previewCard = done.previewCard || (draft && legacyPreview(draft))
    reply.school = done.school
    updateHistory({
      id, title: current.value?.title || prompt.slice(0, 28), messages: [...messages.value],
      knowledge: body.knowledge, imageFileName: done.imageFileName, regenerate: done.regenerate,
      studentEdit: pending ? done.studentEdit : null,
      schoolSubmission: pending ? done.schoolSubmission : null,
    })
    if (!repeat && file?.image) reusePicture.value = true
    scroll()
  } catch (error) {
    const stopped = controller.signal.aborted || error.name === 'AbortError'
    if (stopped && reply.content.trim()) {
      reply.stopped = true
      if (!reply.school) reply.retryBody = body
    } else if (repeat) {
      messages.value.splice(-1, 1, original)
    } else {
      messages.value.splice(-2)
      if (sentAt === editSeq && !input.value) {
        input.value = prompt
        attachment.value = file
        retryId = body.requestId
      }
    }
    if (!stopped) notify(error.message)
    scroll()
  } finally {
    controller = undefined
    loading.value = false
    stage.value = ''
  }
}
</script>

<template>
  <section class="chat-layout">
    <aside class="history" :class="{shown: historyOpen}">
      <div class="history-title"><Clock3 :size="16"/><strong>会话记录</strong><button class="icon-btn history-close" @click="historyOpen = false" aria-label="关闭会话记录"><X :size="17"/></button></div>
      <button class="button new-chat" :disabled="busy" @click="openChat()"><Plus :size="17"/> 新建对话</button>
      <input v-if="history.length > 4" v-model="filter" class="history-search" placeholder="搜索会话">
      <div class="history-items">
        <div v-for="row in filtered" :key="row.id" class="history-row" :class="{selected: active === row.id}">
          <button class="history-select" :disabled="busy" @click="openChat(row)" :title="row.title"><MessageSquare :size="14"/><span>{{ row.title }}</span></button>
          <button class="icon-btn history-delete" :disabled="busy" @click="remove(row)" aria-label="删除会话"><Trash2 :size="14"/></button>
        </div>
        <div v-if="!filtered.length" class="history-empty">{{ history.length ? '没有匹配的会话' : '发送消息后，会话会出现在这里。' }}</div>
      </div>
    </aside>
    <div class="chat-panel">
      <button class="button mobile-history" @click="historyOpen = !historyOpen"><Clock3 :size="16"/> 会话记录</button>
      <div ref="box" class="chat-scroll" @scroll="trackScroll" :class="{welcome: !messages.length}">
        <div v-if="!messages.length" class="welcome-inner">
          <div class="eyebrow"><Sparkles :size="15"/>课工坊 · 智能对话</div>
          <h1>教学与教务一体化智能助手</h1>
          <p>一起备课、查找教学资料，或查询权限内的教务数据。办理业务前，请先核对预览。</p>
          <button class="intro-link" @click="send(starter.prompt)"><BookOpen :size="17"/>了解这个平台与当前对话栏<ChevronRight :size="16"/></button>
          <div class="prompt-row">
            <button v-for="item in chatExamples" :key="item.label" class="prompt" @click="input = item.prompt">
              <strong>{{ item.label }}</strong><span>{{ item.prompt }}</span>
            </button>
          </div>
          <div class="shortcut-grid">
            <button v-for="card in shortcuts" :key="card.id" class="shortcut" @click="emit('navigate', card.id)">
              <span class="shortcut-icon" :class="card.color"><component :is="card.icon" :size="20"/></span><ArrowUpRight class="shortcut-arrow" :size="17"/>
              <strong>{{ card.label }}</strong><small>{{ card.detail }}</small>
            </button>
          </div>
        </div>
        <div v-else class="messages" aria-live="polite">
          <article v-for="(message,index) in messages" :key="index" class="message" :class="message.role">
            <template v-if="message.role === 'assistant'">
              <div class="message-author"><span class="assistant-mark"><Sparkles :size="16"/></span>课工坊助手</div>
              <div v-if="message.content && (!message.previewCard || message.previewCard.legacy)" class="prose" v-html="markdown(message.content)"></div>
              <div v-if="!message.content && loading && index === messages.length - 1" class="muted" role="status">{{ stage }}…</div>
              <SchoolPreviewCard v-if="message.previewCard" :card="message.previewCard"
                :active="message.previewCard.draftId === activeDraft?.id" :busy="busy" @decide="decideChange"/>
              <div v-if="message.content" class="message-actions">
                <span v-if="message.stopped" class="muted">已停止生成</span>
                <button class="button small bare" @click="copyAnswer(message)">
                  <Check v-if="copied === message" :size="14"/><Copy v-else :size="14"/>
                  {{ copied === message ? '已复制' : '复制' }}
                </button>
                <button v-if="index === messages.length - 1 && regeneration" class="button small bare"
                  :disabled="busy || uploading" @click="send(null, regeneration)"><RefreshCw :size="14"/>重新生成</button>
              </div>
            </template>
            <div v-else class="bubble">{{ message.content }}<small v-if="message.fileName"><FileText :size="13"/> {{ message.fileName }}</small></div>
          </article>
        </div>
      </div>
      <div class="composer-area">
        <form class="composer" @submit.prevent="send()">
          <div v-if="attachment" class="attachment"><FileText :size="15"/>{{ attachment.name }}<button class="icon-btn" type="button" aria-label="移除附件" @click="clearAttachment"><X :size="14"/></button></div>
          <label v-else-if="previousPicture && model?.vision && !library && !webSearch" class="attachment">
            <input v-model="reusePicture" type="checkbox" :disabled="loading">沿用图片 · {{ previousPicture }}
          </label>
          <div v-if="library" class="attachment"><FolderOpen :size="15"/>{{ library.scope === 'school' && library.documentId ? '学校共享 · ' : '' }}{{ library.label }}<button class="icon-btn" type="button" aria-label="移除资料选择" :disabled="loading" @click="library = null"><X :size="14"/></button></div>
          <textarea v-model="input" aria-label="消息" rows="2" maxlength="8000" placeholder="输入备课或教务问题…" @keydown.enter.exact="(e) => { if (!e.isComposing) { e.preventDefault(); send() } }"></textarea>
          <div class="composer-bottom"><div class="composer-tools">
            <input ref="filePicker" type="file" hidden accept=".txt,.md,.csv,.docx,.pdf,.png,.jpg,.jpeg,.webp,.gif" @change="attach">
            <button type="button" class="button bare" :disabled="busy || !!library" :title="library ? '移除资料选择后可添加附件' : undefined" @click="filePicker.click()"><Paperclip :size="16"/>{{ uploading ? '正在读取附件…' : '附件' }}</button>
            <button v-if="capabilities.thinking" type="button" class="button bare" :aria-pressed="thinking" :disabled="loading" @click="thinkingChoice = !thinking"><Brain :size="16"/>深度思考</button>
            <button v-if="capabilities.webSearch" type="button" class="button bare" :aria-pressed="webSearch" :disabled="loading || !!library" :title="library ? '移除资料选择后可联网' : undefined" @click="webChoice = !webSearch"><Globe :size="16"/>联网搜索</button>
            <button type="button" class="button bare" :disabled="uploading || loading || !!attachment" :title="attachment ? '移除当前附件后可选资料' : undefined" @click="knowledgeOpen = true"><FolderOpen :size="16"/>我的资料</button>
            <span class="model-label"><span></span>{{ mode.mode === 'model' ? mode.model : '教学助手' }}</span>
          </div>
          <button v-if="loading" type="button" class="send-btn" aria-label="停止生成" @click="controller?.abort()"><Square :size="16"/></button>
          <button v-else type="submit" class="send-btn" :disabled="!input.trim() || uploading || busy" aria-label="发送消息"><ArrowUp :size="20"/></button></div>
        </form>
        <div class="composer-note">{{ mode.mode === 'demo' ? '当前为离线演示 · 生成内容请由教师复核' : 'AI 生成内容请由教师复核' }}</div>
      </div>
    </div>
    <ChatKnowledge v-if="knowledgeOpen" @close="knowledgeOpen = false" @select="library = $event" @changed="documentChanged"/>
  </section>
</template>
