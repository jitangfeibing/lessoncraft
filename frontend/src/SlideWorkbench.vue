<script setup>
import { computed, ref, shallowRef, watch } from 'vue'
import {
  ArrowDown, ArrowLeft, ArrowUp, ChevronDown, Clapperboard, Download, History,
  LoaderCircle, Palette, PanelRightClose, PanelRightOpen, Plus, RotateCw, Save, Sparkles, Trash2, Undo2,
} from 'lucide-vue-next'
import SlideConversation from './SlideConversation.vue'
import SlidePageDrawer from './SlidePageDrawer.vue'
import SlidePreview from './SlidePreview.vue'
import SlideThemeGallery from './SlideThemeGallery.vue'
import { api, notify } from './client'
import { blankSlide } from './slideStudioData'
import { titleTextNodes } from './slideSvg'

const props = defineProps({
  grade: String,
  templates: Array,
  capabilities: Object,
  job: Object,
  pollingError: String,
  busy: String,
})
const title = defineModel('title', { type: String, default: '' })
const theme = defineModel('theme', { type: String, default: '' })
const pages = defineModel('pages', { type: Array, required: true })
const messages = defineModel('messages', { type: Array, required: true })
const diagnostics = defineModel('diagnostics', { type: Array, default: () => [] })
const legacyCover = defineModel('legacyCover', { type: Boolean, default: true })
const emit = defineEmits(['save', 'export', 'transferMicro', 'backOutline', 'openHistory'])

const LEGACY_COVER = 'legacy-cover'
const MAX_PAGES = 30
const selection = ref('')
const manualSelection = ref(false)
const titleInput = ref('')
const themeInput = ref('')
const themesOpen = ref(false)
const selectedTheme = computed(() => props.templates.find(item => item.id === themeInput.value))
const rightOpen = ref(true)
const scope = ref('auto')
const pending = ref('')
const drawerBusy = ref(false)
const undoStack = shallowRef([])

const legacy = computed(() => legacyCover.value && pages.value.length > 0)
const visible = computed(() => legacy.value ? [{ id: LEGACY_COVER, title: title.value, layout: 'cover' }, ...pages.value] : pages.value)
const currentIndex = computed(() => Math.max(visible.value.findIndex(item => item.id === selection.value), 0))
const page = computed(() => visible.value[currentIndex.value]?.id === LEGACY_COVER ? null : visible.value[currentIndex.value])
const coverAsset = computed(() => legacy.value ? (pages.value.find(item => item.imageAsset)?.imageAsset || '') : '')
const generating = computed(() => props.job?.status === 'running')
const locked = computed(() => Boolean(generating.value || props.busy || pending.value || drawerBusy.value))
const canDeliver = computed(() => pages.value.length > 0 && pages.value.every(item => item.renderState !== 'pending'))
const pageIssues = computed(() => diagnostics.value.filter(item => page.value && item.pageId === page.value.id))
const issuePages = computed(() => new Set(diagnostics.value.map(item => item.pageId).filter(Boolean)))
const overviewIssue = computed(() => diagnostics.value.find(item => item.kind === 'planning')?.message)
const stages = [
  ['planning', '构思'], ['assets', '配图'], ['rendering', '逐页绘制'], ['finalizing', '整理'],
]
const activeStage = computed(() => props.job?.status === 'done' ? stages.length : stages.findIndex(([key]) => key === props.job?.stage))
const canAdd = computed(() => visible.value.length < MAX_PAGES)
const recent = computed(() => undoStack.value.at(-1))
const quickChips = [
  '这页改成思维导图',
  '全部去掉底部生硬方框',
  '为重点页多配几张插图',
  '把排版改得更有层次感',
]

watch(visible, (items) => {
  if (!items.some(item => item.id === selection.value)) selection.value = items[0]?.id || ''
  if (generating.value && !manualSelection.value && page.value?.renderState === 'pending') {
    const ready = items.find(item => item.renderState === 'ready')
    if (ready) selection.value = ready.id
  }
}, { immediate: true })
watch(title, (value) => { titleInput.value = value }, { immediate: true })
watch(theme, (value) => { themeInput.value = value }, { immediate: true })

function capture(messageIndex) {
  undoStack.value = [...undoStack.value.slice(-19), {
    pages: pages.value, selection: selection.value, title: title.value, theme: theme.value, messageIndex,
    diagnostics: diagnostics.value, legacyCover: legacyCover.value,
  }]
}

function undoLast() {
  const previous = recent.value
  if (!previous || locked.value) return
  undoStack.value = undoStack.value.slice(0, -1)
  pages.value = previous.pages
  selection.value = previous.selection
  title.value = previous.title
  theme.value = previous.theme
  themeInput.value = previous.theme
  diagnostics.value = previous.diagnostics
  legacyCover.value = previous.legacyCover
  if (previous.messageIndex !== undefined) {
    messages.value = messages.value.map((message, index) => index === previous.messageIndex ? { ...message, undone: true } : message)
  }
  notify('已撤销上一处修改')
}

function replacePage(updated) {
  if (!pages.value.some(item => item.id === updated.id)) return
  capture()
  pages.value = pages.value.map(item => item.id === updated.id ? updated : item)
  diagnostics.value = diagnostics.value.filter(item =>
    item.pageId !== updated.id || item.kind !== 'image' || updated.images?.some(image => image.slot === item.slot && !image.asset))
  if (updated.id === pages.value[0]?.id && updated.layout === 'cover') title.value = updated.title
}

function movePage(id, offset) {
  const from = pages.value.findIndex(item => item.id === id)
  const to = from + offset
  const firstMovable = Number(!legacy.value && pages.value[0]?.layout === 'cover')
  if (locked.value || from < firstMovable || to < firstMovable || to >= pages.value.length) return
  capture()
  const next = [...pages.value]
  const [item] = next.splice(from, 1)
  next.splice(to, 0, item)
  pages.value = next
  selection.value = id
}

function insertPage(item) {
  if (!canAdd.value || locked.value) return
  capture()
  const next = [...pages.value]
  const pos = next.findIndex(current => current.id === selection.value) + 1
  next.splice(pos, 0, item)
  pages.value = next
  selection.value = item.id
}

function deletePage(id) {
  if (locked.value || pages.value.length <= 1) return
  const pos = pages.value.findIndex(item => item.id === id)
  if (pos < Number(!legacy.value && pages.value[0]?.layout === 'cover')) return
  capture()
  pages.value = pages.value.filter(item => item.id !== id)
  diagnostics.value = diagnostics.value.filter(item => item.pageId !== id)
  if (selection.value === id) selection.value = pages.value[Math.min(pos, pages.value.length - 1)]?.id || LEGACY_COVER
}

async function updateTitle() {
  const next = titleInput.value.trim()
  if (locked.value || !next || next === title.value) {
    titleInput.value = title.value
    return
  }
  if (legacy.value || pages.value[0]?.layout !== 'cover') {
    capture()
    title.value = next
    return
  }
  const cover = pages.value[0]
  pending.value = '正在更新封面标题…'
  try {
    const { texts } = await api('/slides/patch-text', { method: 'POST', body: { svg: cover.svg, patches: {} } })
    const nodes = titleTextNodes(texts, cover.title)
    if (!nodes.length) throw new Error('未找到对应的封面标题文字。可以在封面下方使用「快速改字」。')
    const patches = Object.fromEntries(nodes.map((node, index) => [node.id, index === 0 ? next : '']))
    const result = await api('/slides/patch-text', { method: 'POST', body: { svg: cover.svg, patches } })
    replacePage({ ...cover, title: next, svg: result.svg })
  } catch (error) {
    titleInput.value = title.value
    notify(error.message)
  } finally {
    pending.value = ''
  }
}

function appendMessage(message) {
  messages.value = [...messages.value, message]
}

async function editDeck(instruction, action = 'edit') {
  if (locked.value) return
  const retheme = action === 'retheme'
  const nextTheme = retheme ? themeInput.value : theme.value
  const editScope = retheme ? 'all' : scope.value
  const inputPages = visible.value
  const targetIndex = currentIndex.value
  if (inputPages.length > MAX_PAGES) return notify('AI 最多处理 30 页（含封面），请先删减一页。')
  if (editScope === 'current' && page.value?.illustration) return notify('此页为历史教学配图，暂不支持在此编辑。')

  const conversation = [...messages.value, { role: 'user', content: instruction }]
  messages.value = conversation
  const replyIndex = conversation.length
  pending.value = retheme ? '正在按新主题重绘整套课件…' : '正在根据要求修改课件…'
  try {
    const result = await api('/slides/chat-edit', {
      method: 'POST',
      body: {
        action, instruction, scope: editScope, currentIndex: targetIndex, themeId: nextTheme,
        title: title.value, grade: props.grade, slides: inputPages,
        messages: conversation.map(({ role, content, undone }) => ({
          role, content: undone ? content + '（本轮修改已撤销）' : content,
        })),
      },
    })
    const next = result.slides || []
    const changed = (result.updatedIndices || []).filter(index => next[index])
    if (next.length && (changed.length || result.structuralChanged)) {
      capture(replyIndex)
      const keepSynthetic = legacy.value && next[0].id === LEGACY_COVER && !next[0].svg?.trim()
      const oldById = new Map(inputPages.map(item => [item.id, item]))
      const changedSet = new Set(changed)
      const updated = next.map((item, index) => {
        if (!changedSet.has(index) && oldById.has(item.id)) return oldById.get(item.id)
        return { ...item, renderState: 'ready' }
      })
      const synthetic = updated.findIndex(item => item.id === LEGACY_COVER)
      if (!keepSynthetic && synthetic >= 0) updated[synthetic] = { ...updated[synthetic], id: crypto.randomUUID() }
      legacyCover.value = keepSynthetic
      pages.value = keepSynthetic ? updated.slice(1) : updated
      if (updated[0]?.layout === 'cover') title.value = updated[0].title
      const survivors = new Map(updated.map(item => [item.id, item]))
      const redrawn = new Set(changed.map(index => next[index].id))
      const retained = diagnostics.value.filter(item => {
        if (!item.pageId) return true
        const slide = survivors.get(item.pageId)
        if (!slide || (item.kind === 'page' && redrawn.has(item.pageId))) return false
        return item.kind !== 'image' || slide.images?.some(image => image.slot === item.slot && !image.asset)
      })
      const incoming = (result.diagnostics || []).filter(item => item.pageId).map(item =>
        item.pageId === LEGACY_COVER && !keepSynthetic ? { ...item, pageId: updated[synthetic]?.id } : item)
      const keyed = new Map([...retained, ...incoming].map(item => [[item.pageId, item.kind, item.slot].join(), item]))
      diagnostics.value = [...keyed.values()]
      if (selection.value === LEGACY_COVER && !keepSynthetic && synthetic >= 0) selection.value = updated[synthetic].id
      if (!survivors.has(selection.value)) selection.value = updated[Math.min(targetIndex, updated.length - 1)].id
      if (retheme) theme.value = nextTheme
    }
    appendMessage({
      role: 'assistant',
      content: result.reply || '本轮修改已结束。',
      updatedPages: changed.map(index => index + 1),
      warnings: [...new Set(result.warnings || [])],
    })
    rightOpen.value = true
  } catch (error) {
    appendMessage({ role: 'assistant', content: '课件修改请求失败。', warnings: [error.message] })
    rightOpen.value = true
  } finally {
    pending.value = ''
  }
}

async function retryPage(slot = '') {
  if (!page.value || locked.value) return
  const target = page.value
  const kind = slot ? 'image' : 'page'
  pending.value = slot ? '正在重试本页配图…' : '正在重绘本页…'
  try {
    const result = await api('/slides/retry-page', {
      method: 'POST',
      body: { page: target, pageIndex: currentIndex.value, slot, themeId: theme.value, title: title.value, grade: props.grade },
    })
    if (result.page?.svg && !result.diagnostics?.some(item => item.kind === 'image')) {
      replacePage({ ...result.page, renderState: 'ready' })
    }
    diagnostics.value = [
      ...diagnostics.value.filter(item =>
        !(item.pageId === target.id && item.kind === kind && (!slot || item.slot === slot))),
      ...(result.diagnostics || []),
    ]
    notify(result.warnings?.[0] || (slot ? '本页配图已更新' : '本页已重绘'))
  } catch (error) {
    const message = error.message
    diagnostics.value = [
      ...diagnostics.value.filter(item =>
        !(item.pageId === target.id && item.kind === kind && (!slot || item.slot === slot))),
      { kind, pageId: target.id, slot, message },
    ]
  } finally {
    pending.value = ''
  }
}

function selectPage(id) {
  if (drawerBusy.value) return
  manualSelection.value = true
  selection.value = id
}

function redrawTheme() {
  if (!selectedTheme.value) return
  themesOpen.value = false
  editDeck('按「' + selectedTheme.value.name + '」重绘整套课件，保留页序、教学内容和配图。', 'retheme')
}
</script>

<template>
  <div class="workbench">
    <header class="wb-top panel">
      <div class="wb-tools wb-identity">
        <button type="button" class="button small bare" @click="emit('backOutline')"><ArrowLeft :size="15"/>对话大纲</button>
        <input v-model="titleInput" class="title-input" aria-label="课件标题" :disabled="locked" maxlength="120"
               @change="updateTitle" @keydown.enter.prevent="$event.target.blur()">
      </div>
      <div class="wb-tools">
        <button type="button" class="button small" :disabled="locked || !templates.length"
                :aria-expanded="themesOpen" @click="themesOpen = !themesOpen">
          <Palette :size="14"/>{{ selectedTheme?.name || '课件主题' }}<ChevronDown :size="14"/>
        </button>
        <button type="button" class="button small" :disabled="locked || !selectedTheme" @click="redrawTheme">
          <Sparkles :size="14"/>按新主题重绘
        </button>
        <button type="button" class="button small" :disabled="locked || !recent" @click="undoLast"><Undo2 :size="15"/>撤销</button>
      </div>
      <div class="wb-tools">
        <button type="button" class="button small" :disabled="locked || !canDeliver" @click="emit('save')"><Save :size="14"/>{{ busy === 'save' ? '正在保存…' : '保存草稿' }}</button>
        <button type="button" class="button small primary" :disabled="locked || !canDeliver" @click="emit('export')"><Download :size="15"/>{{ busy === 'export' ? '正在导出…' : '导出 PPTX' }}</button>
        <button type="button" class="button small" :disabled="locked || !canDeliver" @click="emit('transferMicro')"><Clapperboard :size="14"/>继续制作微课</button>
        <button type="button" class="button small bare" :disabled="locked" @click="emit('openHistory')"><History :size="14"/>历史草稿</button>
      </div>
    </header>

    <SlideThemeGallery v-if="themesOpen" v-model="themeInput" :templates="templates" :disabled="locked" class="panel"/>

    <section v-if="job" class="generation panel" aria-label="课件生成进度">
      <div class="generation-heading" role="status">
        <strong>{{ job.stageLabel }}</strong>
        <span>页面 {{ job.completedPages }}/{{ job.totalPages }}</span>
        <span v-if="job.totalImages">配图 {{ job.completedImages }}/{{ job.totalImages }}<template v-if="job.failedImages"> · {{ job.failedImages }} 张失败</template></span>
        <b>{{ job.progress }}%</b>
      </div>
      <progress :value="job.progress" max="100" aria-label="课件生成百分比"></progress>
      <ol class="generation-stages">
        <li v-for="([key, label], index) in stages" :key="key" :aria-current="activeStage === index ? 'step' : undefined"
            :class="{ passed: activeStage > index }">{{ label }}</li>
      </ol>
      <p v-if="pollingError || job.error" class="inline-issue" role="status">{{ pollingError || job.error }}</p>
      <details v-if="job.events?.length" class="generation-log">
        <summary>生成记录</summary>
        <ul>
          <li v-for="(event, index) in job.events" :key="event.timestamp + index">
            <time :datetime="event.timestamp">{{ new Date(event.timestamp).toLocaleTimeString('zh-CN') }}</time>
            {{ event.message }}
          </li>
        </ul>
      </details>
    </section>

    <div v-if="overviewIssue || issuePages.size" class="inline-issue deck-issue" role="status">
      <span v-if="overviewIssue">{{ overviewIssue }}</span>
      <span v-if="issuePages.size">{{ issuePages.size }} 页有配图或排版提示。</span>
      <button v-if="issuePages.size && !pageIssues.length" type="button" class="button small"
              @click="selectPage(visible.find(item => issuePages.has(item.id))?.id)">查看相关页</button>
    </div>

    <div class="wb-body" :class="{ 'right-closed': !rightOpen }">
      <aside class="thumbs panel" aria-label="幻灯片列表">
        <div class="thumbs-heading">
          <strong>幻灯片 <small>{{ visible.length }} 页</small></strong>
          <button type="button" class="icon-btn" aria-label="新增空白页" title="新增空白页" :disabled="locked || !canAdd" @click="insertPage(blankSlide())">
            <Plus :size="18"/>
          </button>
        </div>
        <div class="thumbs-list">
          <div v-for="(item, index) in visible" :key="item.id" class="thumb" :class="{ selected: currentIndex === index }">
            <button class="thumb-select" type="button" :aria-current="currentIndex === index ? 'page' : undefined" :disabled="locked && !generating"
                    :aria-label="'第 ' + (index + 1) + ' 页 ' + (item.title || '封面')" @click="selectPage(item.id)">
              <div v-if="item.renderState === 'pending'" class="pending-slide thumb-pending">
                <LoaderCircle v-if="generating" :size="15" class="slide-spinner"/>{{ generating ? '待绘制' : '绘制未完成' }}
              </div>
              <SlidePreview v-else :page="item.id === LEGACY_COVER ? null : item" :title="title" :grade="grade" :template="theme"
                            :cover-asset="coverAsset" compact/>
              <span class="thumb-caption">
                <b>{{ index + 1 }}</b><span>{{ item.title || '封面' }}</span><i v-if="issuePages.has(item.id)" title="有生成提示">!</i>
              </span>
            </button>
            <div v-if="currentIndex === index && (index || (!legacy && item.layout !== 'cover'))" class="thumb-actions">
              <button type="button" class="icon-btn" aria-label="上移当前页" title="上移"
                      :disabled="locked || index <= Number(legacy || visible[0]?.layout === 'cover')"
                      @click="movePage(item.id, -1)"><ArrowUp :size="14"/></button>
              <button type="button" class="icon-btn" aria-label="下移当前页" title="下移" :disabled="locked || index === visible.length - 1" @click="movePage(item.id, 1)"><ArrowDown :size="14"/></button>
              <button type="button" class="icon-btn" aria-label="删除当前页" title="删除" :disabled="locked || pages.length <= 1" @click="deletePage(item.id)"><Trash2 :size="14"/></button>
            </div>
          </div>
        </div>
      </aside>

      <section class="stage panel" aria-label="幻灯片画布">
        <header class="stage-head">
          <strong v-if="visible.length">第 {{ currentIndex + 1 }} / {{ visible.length }} 页</strong>
          <strong v-else>幻灯片画布</strong>
          <div class="wb-tools">
            <button v-if="!rightOpen" type="button" class="button small" @click="rightOpen = true"><PanelRightOpen :size="15"/>打开 AI 对话</button>
          </div>
        </header>
        <div v-if="pageIssues.length" class="page-issues" aria-label="本页生成提示">
          <div v-for="issue in pageIssues" :key="issue.kind + (issue.slot || '')" class="inline-issue" role="status">
            <span>{{ issue.message.replace(/^第 \d+ 页/, '本页') }}</span>
            <button v-if="issue.kind === 'image' && issue.slot && page.renderState !== 'pending'" type="button" class="button small"
                    :disabled="locked" @click="retryPage(issue.slot)"><RotateCw :size="14"/>重试配图</button>
            <button v-if="issue.kind === 'page' && page.renderState !== 'pending'" type="button" class="button small"
                    :disabled="locked" @click="retryPage()"><RotateCw :size="14"/>重绘本页</button>
          </div>
        </div>
        <div class="stage-matte">
          <div v-if="!visible.length || page?.renderState === 'pending'" class="pending-slide" role="status">
            <LoaderCircle v-if="generating" :size="26" class="slide-spinner"/>
            <strong>{{ page?.title || job?.stageLabel }}</strong>
            <span>{{ generating ? (page ? '正在等待本页和配图完成' : '正在准备逐页构图') : '此页尚未生成' }}</span>
            <button v-if="!generating && page" type="button" class="button small" :disabled="locked" @click="retryPage()">
              <RotateCw :size="14"/>重绘本页
            </button>
          </div>
          <SlidePreview v-else :key="selection" :page="page" :title="title" :grade="grade" :template="theme" :cover-asset="coverAsset"
                        :editable="!page?.illustration" :disabled="locked" @update="replacePage" @busy="drawerBusy = $event"/>
        </div>
        <small v-if="page?.svg?.trim() && !page.illustration && page.renderState !== 'pending'" class="canvas-edit-hint">点击画布文字即可直接编辑</small>
        <SlidePageDrawer v-if="visible.length && page?.renderState !== 'pending'" :page="page" :disabled="locked" :image-ready="capabilities.pptImageReady"
                         @update="replacePage" @busy="drawerBusy = $event"/>
      </section>

      <SlideConversation v-show="rightOpen" class="wb-chat" title="AI 修改课件" :messages="messages"
                         :suggestions="quickChips" :pending="pending" :disabled="locked || !canDeliver" :limit="4000"
                         placeholder="告诉我你想怎么修改课件" @send="editDeck">
        <template #header>
          <button type="button" class="icon-btn" aria-label="收起 AI 对话" title="收起 AI 对话" @click="rightOpen = false"><PanelRightClose :size="17"/></button>
        </template>
        <template #empty>可以调整一页的构图，也可以让整套课件采用统一的版式节奏。</template>
        <div class="chat-controls">
          <select v-model="scope" aria-label="AI 修改范围" :disabled="locked">
            <option value="auto">智能识别</option>
            <option value="current">仅改当前页</option>
            <option value="all">应用到整套 PPT</option>
          </select>
          <button v-if="recent?.messageIndex !== undefined" type="button" class="button small bare" :disabled="locked" @click="undoLast">撤销上一轮修改</button>
        </div>
      </SlideConversation>
    </div>
  </div>
</template>

<style scoped>
.workbench { display: grid; gap: 12px; }
.generation { display: grid; gap: 8px; padding: 11px 14px; box-shadow: none; }
.generation-heading { display: flex; align-items: baseline; gap: 8px 16px; flex-wrap: wrap; color: var(--sub); font-size: 12px; }
.generation-heading strong { color: var(--ink); font-size: 14px; }
.generation-heading b { margin-inline-start: auto; color: var(--brand); font-variant-numeric: tabular-nums; }
.generation progress { width: 100%; height: 8px; accent-color: var(--brand); }
.generation-stages { display: grid; grid-template-columns: repeat(4, 1fr); list-style: none; gap: 5px; padding: 0; margin: 0; }
.generation-stages li { padding: 4px; border-radius: 5px; text-align: center; background: #f2f5f3; color: var(--sub); font-size: 12px; }
.generation-stages li.passed, .generation-stages li[aria-current] { color: var(--brand); background: var(--accent); }
.generation-stages li[aria-current] { font-weight: 700; box-shadow: inset 0 0 0 1px var(--brand); }
.generation-log { font-size: 12px; color: var(--sub); }
.generation-log summary { cursor: pointer; width: fit-content; }
.generation-log ul { max-height: 146px; overflow: auto; margin: 6px 0 0; padding: 4px 0; list-style: none; }
.generation-log li { padding: 3px 0; }
.generation-log time { padding-inline-end: 8px; font-variant-numeric: tabular-nums; }
.inline-issue { display: flex; align-items: center; flex-wrap: wrap; gap: 6px 12px; padding: 7px 10px; margin: 0; border-radius: 6px; background: #fff4df; color: #754616; font-size: 12px; }
.deck-issue { border: 1px solid #eadbba; }
.page-issues { display: grid; gap: 5px; padding: 7px 10px; }
.pending-slide { display: grid; place-content: center; justify-items: center; gap: 7px; aspect-ratio: 16/9; background: #f1f5f2; border: 1px dashed #bfcec4; border-radius: 7px; text-align: center; color: var(--sub); }
.pending-slide span { font-size: 12px; }
.thumb-pending { font-size: 11px; gap: 4px; }
.thumb-caption i { color: #8a4a11; font-style: normal; font-weight: 700; margin-inline-start: auto; }
.slide-spinner { animation: slide-spin 1.3s linear infinite; color: var(--brand); }
@keyframes slide-spin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .slide-spinner { animation: none; } }
.wb-top, .wb-tools, .stage-head, .thumbs-heading { display: flex; align-items: center; gap: 7px; flex-wrap: wrap; }
.wb-top { padding: 8px 10px; gap: 8px 14px; justify-content: space-between; box-shadow: none; }
.wb-identity { flex: 1 1 230px; }
.title-input { flex: 1; min-width: 110px; }
.title-input, select { border: 1px solid var(--line); border-radius: 7px; background: #fbfcfb; color: var(--ink); padding: 6px 8px; font-size: 12px; min-height: 31px; }
.title-input { font-size: 14px; font-weight: 700; }
.wb-body { display: grid; grid-template-columns: 205px minmax(0, 1fr) 330px; gap: 12px; align-items: start; --room-height: max(500px, calc(100dvh - 231px)); }
.wb-body.right-closed { grid-template-columns: 205px minmax(0, 1fr); }
.thumbs, .wb-chat { height: var(--room-height); }
.thumbs { display: flex; flex-direction: column; box-shadow: none; }
.thumbs-heading { justify-content: space-between; padding: 7px 10px; border-bottom: 1px solid var(--line); font-size: 13px; }
.thumbs-heading small { color: var(--sub); font-size: 11px; font-weight: 500; margin-left: 3px; }
.thumbs-list { display: grid; align-content: start; gap: 8px; padding: 8px; overflow: auto; scrollbar-width: thin; min-height: 0; }
.thumb { position: relative; min-width: 0; border: 1px solid var(--line); border-radius: 8px; background: #fcfdfc; }
.thumb.selected { border-color: var(--brand); box-shadow: 0 0 0 1px var(--brand); background: #edf6ef; }
.thumb-select { display: grid; gap: 5px; width: 100%; padding: 4px; border: 0; border-radius: 8px; background: transparent; text-align: left; }
.thumb-select:disabled { opacity: .8; }
.thumb-caption { display: flex; gap: 5px; align-items: center; font-size: 11px; min-width: 0; }
.thumb-caption b { color: var(--brand); min-width: 19px; text-align: center; }
.thumb-caption span { overflow: hidden; white-space: nowrap; text-overflow: ellipsis; }
.thumb-actions { position: absolute; top: 7px; right: 7px; display: flex; padding: 1px; border-radius: 6px; background: #fffffff5; box-shadow: 0 1px 6px #193c2927; }
.thumb-actions button { width: 23px; height: 23px; }
.stage { display: grid; gap: 11px; padding: 10px; box-shadow: none; }
.stage-head { justify-content: space-between; font-size: 13px; }
.stage-head select { max-width: 100%; }
.stage-matte { display: grid; justify-items: center; padding: clamp(6px, 1.25vw, 15px); background: #eaf0eb; border-radius: 9px; }
.stage-matte > :deep(.slide-preview) { max-width: 1160px; box-shadow: 0 9px 22px #223e2d16; }
.canvas-edit-hint { color: var(--sub); font-size: 11px; }
.chat-controls { display: flex; align-items: center; flex-wrap: wrap; gap: 4px; }
.chat-controls select { padding: 3px 6px; min-height: 25px; }
@media (max-width: 1420px) {
  .wb-body { grid-template-columns: 172px minmax(0, 1fr) 295px; }
  .wb-body.right-closed { grid-template-columns: 172px minmax(0, 1fr); }
}
@media (max-width: 1150px) {
  .wb-body { grid-template-columns: 145px minmax(0, 1fr) 255px; gap: 8px; }
  .wb-body.right-closed { grid-template-columns: 145px minmax(0, 1fr); }
}
@media (max-width: 950px) {
  .wb-body, .wb-body.right-closed { grid-template-columns: 145px minmax(0, 1fr); }
  .wb-chat { grid-column: 2; height: 480px; }
}
@media (max-width: 690px) {
  .wb-body, .wb-body.right-closed { grid-template-columns: minmax(0, 1fr); }
  .thumbs { height: auto; }
  .thumbs-list { grid-auto-flow: column; grid-auto-columns: 140px; }
  .wb-chat { grid-column: 1; }
}
</style>
