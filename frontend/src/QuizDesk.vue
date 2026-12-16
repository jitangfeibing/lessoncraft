<script setup>
import { computed, nextTick, onMounted, ref, watch } from 'vue'
import { Plus, X } from 'lucide-vue-next'
import { api, exportFile, extract, notify } from './client.js'
import { assembleQuizPaper, fromQuizPaper, exportFormalQuizPaper, fetchQuizFacets } from './quizClient.js'
import { newForm, normalizePaper, flattenPaper, restoreDraft, defaultTitle, adjustmentForm,
  paperSummary, referenceSummary, facetTagIndex, rawTags, tagLabels, materialScore } from './quizPaper.js'
import DraftPicker from './DraftPicker.vue'
import QuizBlueprintPanel from './QuizBlueprintPanel.vue'
import QuizPaperPreview from './QuizPaperPreview.vue'
import QuizRichText from './QuizRichText.vue'

const props = defineProps({ seed:Object })
const form = ref(newForm(props.seed))
const paper = ref(null)
const drafts = ref([])
const id = ref('')
const legacy = ref('')
const busy = ref('')
const locked = ref(false)
const message = ref('')
const adjusting = ref(null)
const dialog = ref(null)
const settings = computed(() => adjusting.value || form.value)
const facets = ref({})
const index = computed(() => facetTagIndex(facets.value, settings.value.knowledgePoints))
const dialogError = ref('')
const actionText = { generate:'正在生成试卷…', save:'正在保存…', export:'正在导出 Word…', extract:'正在提取资料…' }

watch([() => settings.value.subject, () => settings.value.grade], async ([subject, grade], _, cleanup) => {
  const controller = new AbortController()
  cleanup(() => controller.abort())
  facets.value = {}
  try {
    const result = await fetchQuizFacets({ subject, grade }, controller.signal)
    if (!controller.signal.aborted) facets.value = result
  } catch {
    if (!controller.signal.aborted) facets.value = { failed:true }
  }
}, { immediate:true })

async function run(action, work) {
  if (busy.value || locked.value) return
  busy.value = action
  try { await work() }
  catch (error) {
    if (adjusting.value) dialogError.value = error.message
    else notify(error.message)
  }
  finally { busy.value = '' }
}
onMounted(() => run('load', async () => { drafts.value = await api('/drafts/quiz') }))
watch(() => props.seed, seed => { if (seed) reset(seed) })

function reset(seed) {
  form.value = newForm(seed)
  paper.value = null
  adjusting.value = null
  legacy.value = ''
  id.value = ''
  message.value = ''
  locked.value = false
}
function open(draft) {
  const restored = restoreDraft(draft)
  form.value = restored.form
  paper.value = restored.paper
  legacy.value = restored.legacy || ''
  id.value = draft.id
  message.value = ''
}
async function adjust() {
  dialogError.value = ''
  adjusting.value = adjustmentForm(form.value, paper.value)
  await nextTick()
  dialog.value.showModal()
}
function loadMaterial(file) {
  run('extract', async () => { settings.value.material = await extract(file) })
}

async function fromMaterials(title, config) {
  const { grade, subject, difficulty, counts, material, referenceLibrary, notes, knowledgePoints } = config
  const requirements = [notes, tagLabels(knowledgePoints).join('、')].filter(Boolean).join('\n')
  if (requirements.length > 2000 || material.length > 18000) throw new Error('请将要求与知识点控制在 2000 字内，资料原文控制在 18000 字内')
  const result = await api('/generate/quiz', { method:'POST', body:{
    title, grade, subject, difficulty, counts, material, referenceLibrary, notes:requirements,
    scores:Object.fromEntries(Object.keys(counts).map(type => [type, materialScore(type)])),
  } })
  return { title, grade, subject, questions:result.questions.map(q => ({ ...q, subject, score:q.type === 'composite' ? q.score : materialScore(q.type), difficulty })) }
}
function generate(file) {
  run('generate', async () => {
    const config = settings.value
    const { subject, grade, mode, sections, fillGaps, enrichMissing } = config
    const knowledgePoints = rawTags(tagLabels(config.knowledgePoints), index.value)
    const paperTitle = config.title.trim() || defaultTitle(config)
    let result
    if (mode === 'paper') result = await fromQuizPaper(file, config)
    else if (config.useMaterial) result = await fromMaterials(paperTitle, config)
    else result = await assembleQuizPaper({ subject, grade, mode, paperTitle, knowledgePoints, sections, fillGaps, enrichMissing })
    if (config !== settings.value) return
    if (!result.questions.length && !result.gaps?.length) throw new Error('未生成题目，请调整要求后重试')
    message.value = mode === 'variant' && result.stats?.variants < result.questions.length
      ? '部分题目未完成改编，请核对后使用。' : ''
    paper.value = normalizePaper(result, config)
    form.value = { ...config, knowledgePoints, title:result.title || paperTitle,
      grade:result.grade || grade, subject:result.subject || subject }
    adjusting.value = null
    legacy.value = ''
  })
}
function save() {
  run('save', async () => {
    const title = form.value.title.trim()
    const current = flattenPaper(paper.value, title)
    const data = { form:form.value, paper:current }
    const content = [title, '共 ' + current.questions.length + ' 题 · 满分 ' + current.totalScore + ' 分',
      ...current.questions.map((q, i) => (i + 1) + '. ' + q.stem)].join('\n\n').slice(0, 60000)
    const draft = await api('/drafts/quiz', { method:'POST', body:{ id:id.value, title, data, content } })
    id.value = draft.id
    drafts.value = [draft, ...drafts.value.filter(item => item.id !== draft.id)]
    notify('试卷草稿已保存')
  })
}
function download(student, includeStem) {
  const current = flattenPaper(paper.value, form.value.title.trim())
  current.questions = current.questions.map(q => ({ ...q, knowledgePoints:tagLabels(q.knowledgePoints) }))
  run('export', () => exportFormalQuizPaper(current, student, includeStem))
}
</script>

<template>
  <section class="page-content quiz-page">
    <div class="page-heading">
      <h1>AI 出题</h1>
      <div class="toolbar">
        <DraftPicker v-if="drafts.length" label="历史草稿" :drafts="drafts" :disabled="!!busy || locked" @open="open"/>
        <button v-else class="button bare" disabled>历史草稿</button>
        <button class="button" :disabled="!!busy || locked" @click="reset()"><Plus :size="15"/>新建</button>
      </div>
    </div>
    <div v-if="paper?.groups.length" class="workbench">
      <div class="summary">
        <span :title="referenceSummary(paper)">{{ paperSummary(paper, form) }}</span>
        <button class="button bare" :disabled="!!busy || locked" @click="adjust">调整要求 ›</button>
      </div>
      <p v-if="busy || message" class="muted" role="status">{{ actionText[busy] || message }}</p>
      <QuizPaperPreview v-model:title="form.title" :paper="paper" :form="form" :tag-index="index" :busy="busy"
        @save="save" @export="download" @lock="locked = $event"/>
    </div>
    <div v-else-if="legacy" class="panel result">
      <QuizRichText :text="legacy"/>
      <button class="button" :disabled="!!busy" @click="run('export', () => exportFile('docx', {title:form.title, content:legacy}))">导出历史稿</button>
    </div>
    <QuizBlueprintPanel v-else :key="form" :form="form" :busy="busy" :facets="facets" :tag-index="index"
      @generate="generate" @extract="loadMaterial"/>
    <dialog v-if="adjusting" ref="dialog" aria-label="调整要求" @cancel.prevent="!busy && (adjusting = null)">
      <button class="icon-btn close" aria-label="关闭" :disabled="!!busy" @click="adjusting = null"><X :size="17"/></button>
      <p v-if="dialogError && !busy" class="danger-text" role="alert">{{ dialogError }}</p>
      <QuizBlueprintPanel :form="adjusting" :busy="busy" :facets="facets" :tag-index="index" updating
        @generate="generate" @extract="loadMaterial"/>
    </dialog>
  </section>
</template>

<style scoped>
.quiz-page{width:100%;max-width:none;min-width:0;background:#f5f8f5;padding:18px clamp(12px,2.4vw,36px) 40px}
.page-heading{align-items:center;flex-direction:row;flex-wrap:wrap;margin:0 0 12px}
.page-heading h1{font-size:23px;letter-spacing:-.02em}
.page-heading .toolbar select{max-width:110px;font-size:13px;border-color:transparent;background:transparent}
.workbench,.result{width:min(100%,980px);margin:auto}
.page-heading .toolbar,.summary{flex-wrap:wrap}
.summary{display:flex;align-items:center;justify-content:space-between;gap:10px;margin:0 0 10px;color:var(--sub);font-size:14px}
.summary span{flex:1 1 260px;overflow-wrap:anywhere}
.summary button{color:var(--brand)}
.muted{margin:0 0 10px}
dialog{width:min(780px,96vw);max-height:94dvh;padding:0;border:0;border-radius:20px;color:inherit;background:var(--surface)}
dialog::backdrop{background:#172a2244}
dialog p{padding:18px 50px 12px 20px;font-size:14px}
.close{position:absolute;top:12px;right:12px;z-index:1}
@media(max-width:520px){.page-heading h1{font-size:19px}.toolbar{gap:2px}.button{padding:7px}.summary{font-size:13px}}
</style>
