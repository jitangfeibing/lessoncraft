<script setup>
import { computed, onBeforeUnmount, onMounted, ref, shallowRef } from 'vue'
import { History, Plus, Presentation, X } from 'lucide-vue-next'
import SlideStepOutline from './SlideStepOutline.vue'
import SlideStepStart from './SlideStepStart.vue'
import SlideWorkbench from './SlideWorkbench.vue'
import { api, exportFile, fetchMedia, notify, uploadSlideImage } from './client'
import { blankSlide, deckMarkdown, hasSvgCover, outlineFromPages, textDraftPages } from './slideStudioData'

const props = defineProps({ seed: Object })
const emit = defineEmits(['transfer'])

const step = ref('start')
const busy = ref('')
const draftId = ref('')
const draftList = ref([])
const historyOpen = ref(false)
const historyLoading = ref(false)
const workbenchVersion = ref(0)

const prompt = ref('')
const title = ref(props.seed?.title || '')
const grade = ref(props.seed?.grade || '')
const subject = ref('')
const sourceText = ref(props.seed?.content || '')
const sourceName = ref(props.seed?.content ? '来自教案设计' : '')
const images = ref([])
const materialName = computed(() => [sourceName.value, ...images.value.map(image => image.name)].filter(Boolean).join('、'))
const outline = ref('')
const outlineMessages = ref([])
const quickReplies = ref([])
const deckMessages = ref([])
const deckTitle = ref('')
const deckGrade = ref('')
const deckDiagnostics = ref([])
const legacyCover = ref(true)
const generatedOutline = ref(null)
const job = shallowRef(null)
const pollingError = ref('')
let jobTimer
let jobRequest
let disposed = false

const library = ref(null)
const libraryFailed = ref(false)
const theme = ref('')
const deckTheme = ref('')
const suggestedTheme = ref('')
const themePicked = ref(false)
const pages = ref([])
const hasDeck = computed(() => Boolean(pages.value.length || job.value?.jobId))
const generating = computed(() => job.value?.status === 'running')
const outlineChanged = computed(() => generatedOutline.value !== null && outline.value !== generatedOutline.value)
const pageCount = computed(() => generating.value ? job.value.totalPages : pages.value.length + Number(legacyCover.value && pages.value.length > 0))
const templates = computed(() => library.value?.templates || [])
const defaultTheme = computed(() => library.value?.defaultTemplate || 'editorial-warm')
const capabilities = computed(() => library.value?.capabilities || {})
const legacyThemes = {
  'forge-academic': 'swiss-academic', 'forge-chalk': 'chalk-studio', 'forge-editorial': 'editorial-warm',
  'forge-nordic': 'stem-blueprint', classroom: 'lessoncraft-fresh', inquiry: 'stem-blueprint',
  example: 'vibrant-workshop', review: 'oriental-ink', 学术严谨: 'swiss-academic', 黑板粉笔: 'chalk-studio',
  人文典雅: 'editorial-warm', 北欧灰蓝: 'stem-blueprint', 青禾课堂: 'lessoncraft-fresh', 深蓝探究: 'stem-blueprint',
  暖陶精讲: 'vibrant-workshop', 绛紫梳理: 'oriental-ink',
}

function themeId(value) {
  const id = legacyThemes[value] || value
  return templates.value.find(item => item.id === id || item.name === id)?.id || id || defaultTheme.value
}

async function loadLibrary() {
  libraryFailed.value = false
  try {
    library.value = await api('/slides/templates')
    theme.value = themeId(theme.value)
    deckTheme.value = themeId(deckTheme.value)
  } catch (error) {
    libraryFailed.value = true
    notify(error.message)
  }
}

async function showHistory() {
  historyOpen.value = true
  if (historyLoading.value) return
  historyLoading.value = true
  try {
    draftList.value = await api('/drafts/slides')
  } catch (error) {
    notify(error.message)
  } finally {
    historyLoading.value = false
  }
}

onMounted(() => {
  const initialTheme = loadLibrary()
  if (sourceText.value.trim()) {
    startOutline('请将这份教案转为结构清晰、带互动和重点配图的课堂课件。', initialTheme)
  }
})

onBeforeUnmount(() => {
  disposed = true
  clearImages()
  clearTimeout(jobTimer)
  jobRequest?.abort()
})

function selectTheme(value) {
  themePicked.value = true
  theme.value = value
}

function syncDeckTheme(value) {
  deckTheme.value = value
  theme.value = value
  themePicked.value = true
}

function clearImages() {
  for (const image of images.value) {
    if (image.url) URL.revokeObjectURL(image.url)
  }
  images.value = []
}

function materials() {
  return {
    sourceText: sourceText.value.trim(),
    uploadedImages: images.value.filter(image => image.asset).map(({ asset, name }) => ({ asset, name })),
  }
}

async function prepareMaterials() {
  const results = await Promise.allSettled(images.value.map(async image => {
    if (image.asset) return
    try {
      const asset = await uploadSlideImage(image.file)
      if (!asset) throw new Error('未取得图片资源，请重试')
      image.asset = asset
      image.error = ''
    } catch (error) {
      image.error = error.message
      throw error
    }
  }))
  if (results.some(result => result.status === 'rejected')) {
    throw new Error('部分图片上传失败，请重试')
  }
  return materials()
}

function startOutline(text = prompt.value, libraryReady) {
  const instruction = text.trim() || '请根据导入的图文素材整理一份课件大纲。'
  return sendOutline(instruction, libraryReady, true)
}

async function sendOutline(content, libraryReady, enterOutline = false) {
  if (busy.value || !content.trim()) return
  busy.value = 'outline'
  try {
    const input = await prepareMaterials()
    if (disposed) return
    if (enterOutline) step.value = 'outline'
    outlineMessages.value = [...outlineMessages.value, { role: 'user', content }]
    await libraryReady
    const result = await api('/slides/chat-outline', {
      method: 'POST',
      body: {
        messages: outlineMessages.value,
        currentOutline: outline.value,
        title: title.value,
        grade: grade.value,
        ...input,
        sourceName: materialName.value,
        themeId: themeId(theme.value),
      },
    })
    const unchanged = outline.value && result.outlineMarkdown === outline.value
    title.value = result.title || title.value
    grade.value = result.grade || grade.value
    outline.value = result.outlineMarkdown || outline.value
    suggestedTheme.value = result.suggestedThemeId || ''
    if (!themePicked.value && suggestedTheme.value) theme.value = suggestedTheme.value
    quickReplies.value = result.quickReplies || []
    const message = { role: 'assistant', content: result.reply, warnings: result.warnings || [] }
    if (result.mode === 'demo' && unchanged && !message.warnings.length) message.warnings = ['当前为离线演示，大纲可以手动编辑。']
    outlineMessages.value = [...outlineMessages.value, message]
  } catch (error) {
    if (step.value === 'start') {
      notify(error.message)
    } else {
      outlineMessages.value = [...outlineMessages.value, { role: 'assistant', content: '大纲请求失败。', warnings: [error.message] }]
      quickReplies.value = [content]
    }
  } finally {
    busy.value = ''
  }
}

function enterBlankWorkbench() {
  if (!hasDeck.value) {
    title.value ||= '教学课件'
    deckTitle.value = title.value
    deckGrade.value = grade.value
    pages.value = [blankSlide()]
    deckTheme.value = themeId(theme.value)
  }
  step.value = 'workbench'
}

function applyJob(snapshot) {
  job.value = snapshot
  pages.value = (snapshot.slides || []).map((incoming, index) => {
    const current = pages.value[index]
    return current?.id === incoming.id && current.renderState === 'ready' ? current : incoming
  })
  deckDiagnostics.value = snapshot.diagnostics || []
}

async function pollJob(jobId) {
  if (disposed || job.value?.jobId !== jobId || !generating.value) return
  const request = new AbortController()
  jobRequest = request
  try {
    const snapshot = await api('/slides/generate-jobs/' + jobId, { signal: request.signal })
    if (request.signal.aborted || job.value?.jobId !== jobId) return
    pollingError.value = ''
    applyJob(snapshot)
    if (snapshot.status === 'done') notify('已生成 ' + pages.value.length + ' 页课件')
  } catch (error) {
    if (request.signal.aborted || job.value?.jobId !== jobId) return
    if ([401, 404].includes(error.status)) {
      job.value = { ...job.value, status: 'failed', stage: 'failed', stageLabel: '无法读取生成任务', error: error.message }
    } else {
      pollingError.value = '进度连接暂时中断，正在重连。'
    }
  } finally {
    if (!request.signal.aborted && generating.value && job.value?.jobId === jobId) {
      jobTimer = setTimeout(() => pollJob(jobId), pollingError.value ? 2500 : 1000)
    }
  }
}

async function generateDeck() {
  if (busy.value || generating.value) return
  busy.value = 'generate'
  try {
    const input = await prepareMaterials()
    if (disposed) return
    const submittedOutline = outline.value
    const heading = submittedOutline.match(/^#[ \t]+(.+)$/m)?.[1]?.trim()
    const submittedTitle = (heading || title.value || '教学课件').slice(0, 120)
    const selectedTheme = themeId(theme.value)
    const submittedGrade = grade.value
    const result = await api('/slides/generate-jobs', {
      method: 'POST',
      body: {
        title: submittedTitle,
        grade: submittedGrade,
        themeId: selectedTheme,
        outlineMarkdown: submittedOutline,
        ...input,
      },
    })
    if (disposed) return
    if (!result.jobId) throw new Error('未取得课件生成任务，请稍后重试')
    title.value = submittedTitle
    setDeckIdentity(submittedTitle, submittedGrade)
    deckTheme.value = selectedTheme
    legacyCover.value = false
    pollingError.value = ''
    applyJob(result)
    generatedOutline.value = submittedOutline
    deckMessages.value = []
    workbenchVersion.value++
    step.value = 'workbench'
    void pollJob(result.jobId)
  } catch (error) {
    notify(error.message)
  } finally {
    busy.value = ''
  }
}

function setDeckIdentity(name, targetGrade) {
  deckTitle.value = name
  deckGrade.value = targetGrade
}

function deckPayload() {
  return {
    title: deckTitle.value.trim() || '教学课件',
    grade: deckGrade.value,
    template: themeId(deckTheme.value),
    content: deckMarkdown(pages.value),
    slides: pages.value,
    legacyCover: legacyCover.value,
  }
}

async function saveDraft() {
  if (busy.value || generating.value || !pages.value.length || pages.value.some(page => page.renderState === 'pending')) return
  busy.value = 'save'
  try {
    const { content, ...deck } = deckPayload()
    const draft = await api('/drafts/slides', {
      method: 'POST',
      body: {
        id: draftId.value, title: deck.title, content,
        data: {
          ...deck,
          subject: subject.value,
          ...materials(),
          sourceName: sourceName.value,
          outlineMarkdown: outline.value,
          generatedOutline: generatedOutline.value,
          outlineMessages: outlineMessages.value,
          quickReplies: quickReplies.value,
          suggestedThemeId: suggestedTheme.value,
          deckMessages: deckMessages.value,
          deckDiagnostics: deckDiagnostics.value,
        },
      },
    })
    draftId.value = draft.id
    notify('课件草稿已保存')
  } catch (error) {
    notify(error.message)
  } finally {
    busy.value = ''
  }
}

async function exportPptx() {
  if (busy.value || generating.value || !pages.value.length || pages.value.some(page => page.renderState === 'pending')) return
  busy.value = 'export'
  try {
    await exportFile('pptx', deckPayload())
  } catch (error) {
    notify(error.message)
  } finally {
    busy.value = ''
  }
}

function openDraft(draft) {
  if (busy.value || generating.value) return
  const data = draft.data || {}
  draftId.value = draft.id
  title.value = data.title || draft.title || '教学课件'
  grade.value = data.grade || ''
  setDeckIdentity(title.value, grade.value)
  job.value = null
  pollingError.value = ''
  deckDiagnostics.value = data.deckDiagnostics || []
  subject.value = data.subject || ''
  clearImages()
  for (const item of (Array.isArray(data.uploadedImages) ? data.uploadedImages : []).slice(0, 4)) {
    if (!item?.asset || images.value.some(image => image.asset === item.asset)) continue
    images.value.push({ id: item.asset, asset: item.asset, name: item.name || item.asset, url: '', error: '' })
  }
  for (const image of images.value) {
    void fetchMedia('/slides/assets/' + encodeURIComponent(image.asset)).then(blob => {
      if (images.value.includes(image)) image.url = URL.createObjectURL(blob)
    }).catch(() => { image.error = '无法载入图片预览' })
  }
  sourceText.value = data.sourceText || (typeof data.outline === 'string' ? data.outline : '')
  sourceName.value = data.sourceName || ''
  theme.value = deckTheme.value = themeId(data.template)
  themePicked.value = true
  suggestedTheme.value = data.suggestedThemeId || ''
  outlineMessages.value = data.outlineMessages || []
  quickReplies.value = data.quickReplies || []
  deckMessages.value = data.deckMessages || []
  pages.value = Array.isArray(data.slides) && data.slides.length
    ? data.slides.map(page => ({ ...page, id: page.id || crypto.randomUUID() }))
    : textDraftPages(draft.content)
  if (!pages.value.length) pages.value = [blankSlide()]
  legacyCover.value = data.legacyCover ?? !hasSvgCover(pages.value)
  const previousOutline = Array.isArray(data.planOutline) && data.planOutline.length ? data.planOutline : pages.value
  outline.value = data.outlineMarkdown || outlineFromPages(title.value, previousOutline)
  generatedOutline.value = data.generatedOutline ?? outline.value
  workbenchVersion.value++
  step.value = 'workbench'
  historyOpen.value = false
}

function backToOutline() {
  if (!outline.value.trim() && pages.value.length && generatedOutline.value === null) {
    outline.value = outlineFromPages(deckTitle.value, pages.value)
    generatedOutline.value = outline.value
  }
  step.value = 'outline'
}

function resetNew() {
  if (generating.value) return
  draftId.value = prompt.value = title.value = grade.value = subject.value = ''
  sourceText.value = sourceName.value = outline.value = suggestedTheme.value = ''
  clearImages()
  outlineMessages.value = quickReplies.value = deckMessages.value = pages.value = []
  theme.value = deckTheme.value = defaultTheme.value
  themePicked.value = false
  setDeckIdentity('', '')
  job.value = generatedOutline.value = null
  pollingError.value = ''
  legacyCover.value = true
  deckDiagnostics.value = []
  step.value = 'start'
}

function transferToMicro() {
  emit('transfer', 'micro', deckPayload())
}
</script>

<template>
  <section class="page-content studio-page" :class="{ 'studio-wide': step !== 'start' }">
    <nav class="studio-nav" aria-label="课件制作步骤">
      <button type="button" class="button small bare studio-step" :aria-current="step === 'start' ? 'step' : undefined"
              @click="step = 'start'">1. 对话构思</button>
      <button type="button" class="button small bare studio-step" :aria-current="step === 'outline' ? 'step' : undefined"
              @click="backToOutline">2. 课件大纲</button>
      <button type="button" class="button small bare studio-step" :aria-current="step === 'workbench' ? 'step' : undefined"
              :disabled="!hasDeck" @click="step = 'workbench'">3. 课件工作台<span v-if="hasDeck">（{{ pageCount }} 页）</span></button>
      <span class="studio-spacer"></span>
      <button v-if="step === 'outline'" type="button" class="button small bare" :disabled="Boolean(busy) || generating" @click="resetNew">
        <Plus :size="15"/>新建课件
      </button>
      <button v-if="libraryFailed" type="button" class="button small" @click="loadLibrary">重新加载主题</button>
      <button v-if="step === 'outline'" type="button" class="button small bare" :disabled="Boolean(busy) || generating" @click="showHistory">
        <History :size="15"/>历史草稿
      </button>
    </nav>

    <SlideStepStart v-if="step === 'start'" v-model:prompt="prompt" v-model:source-text="sourceText" v-model:images="images"
                    v-model:source-name="sourceName" :busy="Boolean(busy)" @send="startOutline()"
                    @blank="enterBlankWorkbench" @history="showHistory"/>

    <SlideStepOutline v-else-if="step === 'outline'" v-model:outline="outline" :theme="themeId(theme)" @update:theme="selectTheme"
                      :title="title" :grade="grade" :source-name="materialName" :messages="outlineMessages"
                      :quick-replies="quickReplies" :templates="templates" :suggested-theme="suggestedTheme"
                      :busy="busy" :has-deck="hasDeck" :outline-changed="outlineChanged" :generating="generating"
                      @send="sendOutline" @generate="generateDeck" @return-deck="step = 'workbench'"/>

    <SlideWorkbench v-if="hasDeck" v-show="step === 'workbench'" :key="workbenchVersion"
                    v-model:title="deckTitle" v-model:pages="pages" v-model:messages="deckMessages"
                    v-model:diagnostics="deckDiagnostics" v-model:legacy-cover="legacyCover"
                    :theme="themeId(deckTheme)" @update:theme="syncDeckTheme"
                    :grade="deckGrade" :templates="templates" :capabilities="capabilities"
                    :job="job" :polling-error="pollingError" :busy="busy"
                    @save="saveDraft" @export="exportPptx" @transfer-micro="transferToMicro"
                    @back-outline="backToOutline" @open-history="showHistory"/>

    <div v-if="historyOpen" class="modal-backdrop" @click.self="historyOpen = false" @keydown.esc="historyOpen = false">
      <div class="modal" role="dialog" aria-modal="true" aria-label="课件历史草稿">
        <div class="panel-heading">
          <h2>课件历史草稿</h2>
          <button type="button" class="icon-btn" aria-label="关闭" @click="historyOpen = false"><X :size="18"/></button>
        </div>
        <div v-if="historyLoading" class="empty-table" role="status">正在加载草稿…</div>
        <div v-else-if="!draftList.length" class="empty-table">还没有保存过课件草稿</div>
        <button v-for="draft in draftList" :key="draft.id" type="button" class="draft-list" @click="openDraft(draft)">
          <Presentation :size="15"/><span>{{ draft.title }}</span><small>{{ new Date(draft.updatedAt).toLocaleString('zh-CN') }}</small>
        </button>
      </div>
    </div>
  </section>
</template>

<style scoped>
.studio-page { max-width: 1540px; padding: 17px clamp(12px, 1.5vw, 24px) 24px; }
.studio-wide { max-width: 1780px; }
.studio-nav { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; margin-bottom: 11px; }
.studio-step[aria-current="step"] { background: var(--accent); color: var(--brand); font-weight: 700; }
.studio-spacer { flex: 1; }
</style>
