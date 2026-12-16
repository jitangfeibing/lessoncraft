<script setup>
import { computed, onMounted, ref } from 'vue'
import { ArrowRight, Download, FileUp, FolderOpen, History, Lightbulb, Save, Sparkles, X } from 'lucide-vue-next'
import ChatKnowledge from './ChatKnowledge.vue'
import CommentFields from './CommentFields.vue'
import FormField from './FormField.vue'
import LessonRevision from './LessonRevision.vue'
import SlideDraft from './SlideDraft.vue'
import SlideTemplates from './SlideTemplates.vue'
import { tasks } from './catalog'
import { api, exportFile, extract, markdown, notify } from './client'

const props = defineProps({kind:String,label:String,seed:Object})
const emit = defineEmits(['transfer'])
const comment = props.kind === 'comment'
const config = tasks[props.kind]
const form = ref({
  ...(props.seed ? {title:props.seed.title, grade:props.seed.grade || '', outline:props.seed.content || ''} : {}),
})
const output = ref(null)
const slides = ref(null)
const slideLibrary = ref(null)
const libraryError = ref(false)
const savedId = ref('')
const view = ref('edit')
const students = ref([])
const loadingStudents = ref(comment)
const evidence = ref(null)
const drafts = ref([])
const history = ref(false)
const referenceOpen = ref(false)
const revisionOpen = ref(false)
const busy = ref('')
const filePicker = ref(null)
const formatName = computed(() => config.format === 'pptx' ? 'PPTX' : 'Word')
const templateId = computed({
  get: () => {
    const current = form.value.template
    return slideLibrary.value?.templates.find(template => template.id === current || template.name === current)?.id
      || slideLibrary.value?.defaultTemplate || current || ''
  },
  set: id => { form.value.template = id },
})
const required = {
  lesson: ['title','grade','periods'], slides: ['title'], comment: ['studentId','term'],
}
const draftTitle = computed(() => comment
  ? [students.value.find(s => s.id === form.value.studentId)?.name || '学生', form.value.term, '评语'].filter(Boolean).join(' · ')
  : form.value.title || props.label)
const commentReady = computed(() => Boolean(form.value.term && students.value.some(student => student.id === form.value.studentId)))
const canGenerateComment = computed(() => commentReady.value && evidence.value
  && (Object.values(evidence.value.records).some(rows => rows.length) || form.value.notes?.trim()))
const exportPages = computed(() => slides.value?.map(page => ({...page, title:page.title.trim(),
  points:page.points.map(line => line.trim()).filter(Boolean), tasks:page.tasks.map(line => line.trim()).filter(Boolean),
})))
const slideProblem = computed(() => {
  if (exportPages.value?.some(page => !page.title)) return '请填写每张幻灯片的标题'
  if (exportPages.value?.some(page => page.points.length > 10 || page.tasks.length > 6)) return '每页最多填写 10 条要点和 6 条课堂任务'
  return ''
})

function options(field) {
  return field.options.map(label => ({value:label,label}))
}
async function loadDrafts() {
  try { drafts.value = await api('/drafts/' + props.kind) } catch (error) { notify(error.message) }
}
async function loadSlideLibrary() {
  libraryError.value = false
  try { slideLibrary.value = await api('/slides/templates') }
  catch (error) { libraryError.value = true; notify(error.message) }
}
onMounted(loadDrafts)
onMounted(async () => {
  if (props.kind === 'comment') {
    try { students.value = await api('/records/students') }
    catch (error) { notify(error.message) }
    finally { loadingStudents.value = false }
  } else if (props.kind === 'slides') await loadSlideLibrary()
})
function openDraft(draft) {
  evidence.value = null
  const {slides: savedPages, ...data} = draft.data || {}
  form.value = props.kind === 'slides' ? {template:'classroom', ...data} : data
  slides.value = savedPages ?? null
  output.value = draft.content
  savedId.value = draft.id
  history.value = false
}
function sample() {
  output.value = null
  slides.value = null
  savedId.value = ''
  form.value = props.kind === 'slides' ? {...slideLibrary.value.sample, template:templateId.value} : {...config.sample}
}
function resetComment() {
  output.value = null
  savedId.value = ''
  evidence.value = null
}
function handwrite() {
  if (output.value === null) output.value = ''
  view.value = 'edit'
}
function referenceChanged(id, document) {
  if (form.value.referenceLibrary?.documentId !== id) return
  if (document?.published) form.value.referenceLibrary.label = document.fileName
  else delete form.value.referenceLibrary
}
function adoptLessonRevision(content) {
  output.value = content
  view.value = 'edit'
}
async function generate() {
  if (busy.value) return
  if (comment && !canGenerateComment.value) return notify('请先核对本学期依据')
  if (required[props.kind].some(key => !String(form.value[key] ?? '').trim())) return notify('请填写标题或学生，以及对应的必填信息')
  if (props.kind === 'lesson' && (!Number.isInteger(Number(form.value.periods)) || Number(form.value.periods) < 1 || Number(form.value.periods) > 20)) return notify('请填写 1 至 20 的整数课时')
  busy.value = 'generate'
  try {
    let body = form.value
    if (comment) body = {...body, evidenceVersion:evidence.value.version}
    else if (props.kind === 'slides') body = {...body, template:templateId.value}
    const result = await api('/generate/' + props.kind, {method:'POST',body})
    output.value = result.content
    slides.value = result.slides ?? null
    view.value = 'edit'
  } catch (error) {
    if (comment && error.message.includes('依据已变化')) evidence.value = null
    notify(error.message)
  }
  finally { busy.value = '' }
}
async function save() {
  if (slideProblem.value) return notify(slideProblem.value)
  busy.value = 'save'
  try {
    const pages = exportPages.value
    const sections = pages?.map(page => {
      const bullets = page.points.concat(page.tasks).map(line => `- ${line}`)
      const table = page.layout === 'experiment' && page.table ? [page.table.headers, ...page.table.rows].map(row => row.join(' | ')) : []
      return [`## ${page.title}`, page.focus, ...bullets, ...table, page.source && `参考 · ${page.source}`].filter(Boolean).join('\n')
    })
    const content = sections ? sections.join('\n\n') : output.value
    const data = props.kind === 'slides' ? {...form.value, template:templateId.value, ...(pages && {slides:pages})} : form.value
    const draft = await api('/drafts/' + props.kind, {method:'POST',body:{id:savedId.value,title:draftTitle.value,data,content}})
    savedId.value = draft.id
    await loadDrafts()
    notify('草稿已保存')
  } catch (error) { notify(error.message) }
  finally { busy.value = '' }
}
async function download() {
  if (slideProblem.value) return notify(slideProblem.value)
  busy.value = 'export'
  try {
    const body = {title:draftTitle.value, content:output.value}
    if (props.kind === 'slides') Object.assign(body, {template:templateId.value, grade:form.value.grade || '', slides:exportPages.value})
    await exportFile(config.format, body)
  }
  catch (error) { notify(error.message) }
  finally { busy.value = '' }
}
async function importFile(event) {
  const file = event.target.files[0]
  event.target.value = ''
  if (!file) return
  busy.value = 'import'
  try {
    const text = await extract(file)
    form.value[{lesson:'teachingContent',slides:'outline'}[props.kind] || 'notes'] = text
    notify('已导入 ' + file.name)
  } catch (error) { notify(error.message) }
  finally { busy.value = '' }
}
</script>

<template>
  <section class="page-content">
    <div class="page-heading"><div><div class="eyebrow">{{ kind === 'comment' ? '教务助手' : '教学工具' }}</div><h1>{{ label }}</h1><p>{{ config.description }}</p></div><button class="button" @click="history = true"><History :size="17"/> 历史草稿</button></div>
    <div class="task-grid">
      <form class="panel task-form" @submit.prevent="generate()">
        <div class="panel-heading"><div><h2>{{ comment ? '选择学生' : '填写任务要求' }}</h2></div><button v-if="!comment" type="button" class="button small" :disabled="!!busy || (kind === 'slides' && !slideLibrary)" @click="sample"><Lightbulb :size="15"/> 填入示例</button></div>
        <CommentFields v-if="comment" v-model="form" :students="students" :loading="loadingStudents" :disabled="!!busy" @changed="resetComment" @evidence="evidence = $event"/>
        <div v-else class="field-grid">
          <FormField v-for="field in config.fields" :key="field.key" v-model="form[field.key]" :field="field" :options="options(field)"/>
        </div>
        <SlideTemplates v-if="slideLibrary" v-model="templateId" :templates="slideLibrary.templates" :disabled="!!busy"/>
        <button v-else-if="libraryError" type="button" class="button small" @click="loadSlideLibrary">重试加载模板</button>
        <div class="toolbar task-actions">
          <input ref="filePicker" hidden type="file" accept=".txt,.md,.csv,.docx,.pdf,.jpg,.jpeg,.png" @change="importFile">
          <button v-if="kind !== 'comment'" class="button" type="button" :disabled="!!busy" @click="filePicker.click()"><FileUp :size="16"/> {{ busy === 'import' ? '读取中…' : '导入资料' }}</button>
          <button v-if="kind === 'lesson'" class="button" type="button" :disabled="!!busy" @click="referenceOpen = true"><FolderOpen :size="16"/> 参考资料</button>
          <button v-if="comment" type="button" class="button" :disabled="!!busy || !commentReady" @click="handwrite">手写评语</button>
          <button class="button primary" :disabled="!!busy || loadingStudents || (comment && !canGenerateComment)" type="submit"><Sparkles :size="17"/>{{ loadingStudents ? '读取学生…' : busy === 'generate' ? '生成中…' : '生成草稿' }}</button>
        </div>
        <div v-if="kind === 'lesson' && form.referenceLibrary" class="attachment">
          {{ form.referenceLibrary.label }}
          <button class="icon-btn" type="button" aria-label="移除参考资料" :disabled="!!busy" @click="delete form.referenceLibrary"><X :size="14"/></button>
        </div>
      </form>
      <div class="panel result">
        <div class="panel-heading"><h2>{{ slides ? '课件预览' : '成果草稿' }}</h2><span v-if="output && !slides" class="segmented"><button :class="{active:view === 'edit'}" @click="view = 'edit'">编辑</button><button :class="{active:view === 'preview'}" @click="view = 'preview'">预览</button></span></div>
        <div v-if="output === null" class="empty-result"><span><Sparkles :size="26"/></span><strong>{{ busy === 'generate' ? '正在生成草稿…' : '等待生成' }}</strong><p>生成后可以在这里编辑、保存和导出。</p></div>
        <SlideDraft v-else-if="slides" v-model="slides" :title="draftTitle" :grade="form.grade" :outline="form.outline"
                    :template="templateId" :layouts="slideLibrary?.layouts" :role-layouts="slideLibrary?.roleLayouts" :disabled="!!busy"/>
        <textarea v-else-if="view === 'edit'" v-model="output" class="result-editor" aria-label="成果草稿" :disabled="!!busy"></textarea>
        <div v-else class="prose preview" v-html="markdown(output)"></div>
        <div v-if="output" class="toolbar result-actions">
          <button v-if="kind === 'lesson'" class="button" :disabled="!!busy" @click="revisionOpen = true">按章节修订</button>
          <button class="button" :disabled="!!busy" @click="save"><Save :size="16"/> 保存</button>
          <button class="button primary" :disabled="!!busy" @click="download"><Download :size="16"/> 导出 {{ formatName }}</button>
        </div>
        <div v-if="kind === 'lesson' && output" class="toolbar transfer-actions"><button class="button bare" :disabled="!!busy" @click="emit('transfer','slides',{title:form.title,grade:form.grade,content:output})">继续制作课件 <ArrowRight :size="16"/></button><button class="button bare" :disabled="!!busy" @click="emit('transfer','quiz',{title:form.title,grade:form.grade,content:output})">用教案出题 <ArrowRight :size="16"/></button></div>
        <div v-if="kind === 'slides' && output" class="toolbar transfer-actions">
          <button class="button bare" :disabled="!!busy || !!slideProblem" @click="emit('transfer','micro',{title:draftTitle, grade:form.grade, content:output, template:templateId, slides:exportPages})">继续制作微课 <ArrowRight :size="16"/></button>
        </div>
      </div>
    </div>
    <div v-if="history" class="modal-backdrop" @click.self="history = false">
      <section class="modal" role="dialog" aria-modal="true" aria-label="历史草稿">
        <div class="panel-heading"><h2>历史草稿</h2><button class="icon-btn" aria-label="关闭" @click="history = false"><X :size="20"/></button></div>
        <div v-if="!drafts.length" class="empty-table">暂无保存的草稿</div>
        <button v-for="draft in drafts" :key="draft.id" class="draft-list" @click="openDraft(draft)"><span>{{ draft.title }}</span><small>{{ new Date(draft.updatedAt).toLocaleString('zh-CN') }}</small><ArrowRight :size="15"/></button>
      </section>
    </div>
    <ChatKnowledge v-if="referenceOpen" @close="referenceOpen = false" @select="form.referenceLibrary = $event" @changed="referenceChanged"/>
    <LessonRevision v-if="revisionOpen" :content="output" :form="form" @close="revisionOpen = false" @adopt="adoptLessonRevision"/>
  </section>
</template>
