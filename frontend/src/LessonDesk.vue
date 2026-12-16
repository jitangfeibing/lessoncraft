<script setup>
import { computed, onMounted, ref } from 'vue'
import { History, FileUp, FolderOpen, PanelRight, X, Download, Save } from 'lucide-vue-next'
import ChatKnowledge from './ChatKnowledge.vue'
import { api, extract, exportFile, markdown, notify } from './client'
import { lessonPaper } from './lessonPaper'

const emit = defineEmits(['transfer'])
const form = ref({prompt:'',durationMinutes:45,attachments:[]})
const title = ref('')
const content = ref(null)
const savedId = ref('')
const drafts = ref([])
const history = ref()
const picker = ref()
const library = ref(false)
const source = ref(-1)
const busy = ref('')
const plain = ref(false)
const editing = ref(null)
const revision = ref(null)
const paper = computed(() => editing.value?.snapshot ?? lessonPaper(content.value ?? ''))
const delta = computed(() => paper.value.total - form.value.durationMinutes)
const ready = computed(() => !busy.value && content.value?.trim() && title.value.trim())
const sources = computed(() => {
  const {attachments,referenceLibrary} = form.value
  return referenceLibrary ? [...attachments, {name:referenceLibrary.label}] : attachments
})

async function load() {
  try { drafts.value = await api('/drafts/lesson') }
  catch (error) { notify(error.message) }
}
onMounted(load)

function show(text) {
  content.value = text
  plain.value = false
  editing.value = null
  revision.value = null
}
function open(draft) {
  const data = {...draft.data}
  const name = data.title || data.courseName || draft.title || '教案'
  const prompt = data.prompt ?? [name,data.grade,data.knowledgePoints || data.knowledge,
    data.objectives || data.goal,data.extraRequirements || data.notes].filter(Boolean).join('\n')
  const attachments = [...(data.attachments || [])]
  const periods = Number(data.hours || data.periods)
  const durationMinutes = data.durationMinutes || (Number.isInteger(periods) && periods > 0 && periods <= 20 ? periods * 45 : 45)
  if (data.teachingContent && !attachments.length && data.teachingContent.length <= 18000) {
    attachments.push({name:'教学内容',content:data.teachingContent})
    delete data.teachingContent
  }
  form.value = {...data,prompt,attachments,durationMinutes}
  title.value = draft.title || name
  savedId.value = draft.id
  source.value = -1
  show(draft.content)
  history.value.close()
}
function remove(i) {
  if (i < form.value.attachments.length) form.value.attachments.splice(i,1)
  else delete form.value.referenceLibrary
  source.value = -1
}
function changed(id, doc) {
  const refDoc = form.value.referenceLibrary
  if (refDoc?.documentId !== id) return
  if (doc?.published) form.value.referenceLibrary = {...refDoc,label:doc.fileName}
  else remove(form.value.attachments.length)
}
async function upload(event) {
  const files = [...event.target.files]
  event.target.value = ''
  busy.value = 'upload'
  source.value = -1
  for (const file of files) {
    if (form.value.attachments.length >= 8) {
      notify('最多上传 8 份教材')
      break
    }
    try { form.value.attachments.push({name:file.name,content:await extract(file)}) }
    catch (error) { notify(file.name + ' · ' + error.message) }
  }
  busy.value = ''
}
async function run(action) {
  if (busy.value) return
  busy.value = action
  try {
    const data = {...form.value}
    const doc = {title:title.value,content:content.value}
    if (action === 'save') {
      data.title = title.value
      const saved = await api('/drafts/lesson',{method:'POST',body:{...doc,data,id:savedId.value}})
      savedId.value = saved.id
      notify('草稿已保存')
      await load()
    } else if (action === 'export') {
      await exportFile('docx',doc)
    } else if (action === 'revise') {
      const r = revision.value
      if (!r.instruction.trim()) return notify('请写下修改要求')
      const result = await api('/generate/lesson',{method:'POST',body:{...data,
        revision:{heading:r.heading,content:r.original,instruction:r.instruction}}})
      r.preview = result.content
    } else {
      if (!data.prompt.trim() && !sources.value.length && !data.teachingContent) {
        return notify('请写下课题或导入资料')
      }
      const result = await api('/generate/lesson',{method:'POST',body:data})
      savedId.value = ''
      title.value = data.prompt.trim().split(/[\n，。]/)[0].slice(0,60) || sources.value[0]?.name || data.title || '教案'
      show(result.content)
    }
  } catch (error) { notify(error.message) }
  finally { busy.value = '' }
}
function transfer(target) {
  emit('transfer',target,{title:title.value,grade:form.value.grade,content:content.value})
}
function replace(start,end,value) {
  content.value = content.value.slice(0,start) + value + content.value.slice(end)
  revision.value = null
}
function adjust(part,n) {
  if (part.minuteStart !== null) {
    replace(part.minuteStart,part.minuteStart + part.minuteLength,String(n))
  } else {
    const at = part.titleStart + part.title.length
    replace(at,at,'（' + n + '分钟）')
  }
}
// 编辑期间固定原分段，允许在正文中换行、粘贴标题，失焦后再解析。
function edit(part,i) {
  if (busy.value) return
  const text = part.body.trimEnd()
  const prefix = content.value.slice(0,part.start)
  editing.value = {i,text,snapshot:paper.value,
    prefix:prefix && !prefix.endsWith('\n') ? prefix + '\n' : prefix,
    suffix:content.value.slice(part.start + text.length)}
}
function updateBody(text) {
  editing.value.text = text
  content.value = editing.value.prefix + text + editing.value.suffix
  revision.value = null
}
function revise(part,i) {
  const footer = content.value.indexOf('**资料库来源**',part.start)
  const next = paper.value.parts.slice(i+1).find(p => !part.level || p.level <= part.level)
  const end = Math.min(next?.offset ?? content.value.length,footer < 0 ? content.value.length : footer)
  const original = content.value.slice(part.start,end).trimEnd()
  if (!original.trim()) return notify('请先写入正文')
  revision.value = {i,heading:part.title || title.value,original,instruction:'',preview:''}
}
function resize(el) {
  el.style.height = 'auto'
  el.style.height = el.scrollHeight + 2 + 'px'
}
const vGrow = {mounted:resize,updated:resize}
const vFocus = {mounted:el => el.focus()}
</script>

<template>
  <section class="page-content lesson">
    <header>
      <h1>教案设计</h1>
      <button :disabled="!!busy" @click="history.showModal()"><History/>历史草稿</button>
      <span class="space"></span>
      <button @click="source = source < 0 ? 0 : -1"><PanelRight/>参考资料 {{ sources.length }}</button>
      <button :disabled="!ready" @click="run('save')"><Save/>保存</button>
      <button :disabled="!ready" @click="run('export')"><Download/>导出 Word</button>
      <i></i>
      <button :disabled="!ready" @click="transfer('slides')">制作课件</button>
      <button :disabled="!ready" @click="transfer('quiz')">出随堂题</button>
    </header>
    <div class="idea">
      <textarea v-model="form.prompt" v-grow rows="1" :disabled="!!busy" placeholder="输入课题与你的想法，也可以直接导入教材后生成…" @keydown.ctrl.enter.prevent="run('generate')"></textarea>
      <input ref="picker" hidden type="file" multiple accept=".pdf,.docx,.txt,.md,.csv,.jpg,.jpeg,.png,.webp" @change="upload">
      <button :disabled="!!busy" @click="picker.click()"><FileUp/>{{ busy === 'upload' ? '读取中…' : '传教材' }}</button>
      <button :disabled="!!busy" @click="library = true"><FolderOpen/>资料库</button>
      <select v-model="form.durationMinutes" aria-label="计划时长" :disabled="!!busy">
        <option v-for="n in [...new Set([40,45,90,form.durationMinutes])]" :key="n" :value="n">{{ n === 90 ? '2课时' : n+'分钟' }}</option>
      </select>
      <button class="button primary" :disabled="!!busy" title="Ctrl + Enter" @click="run('generate')">{{ busy === 'generate' ? '生成中…' : '生成' }}</button>
    </div>
    <div class="files">
      <span v-for="(file,i) in sources" :key="i">
        <button @click="source = i">{{ file.name }} <small v-if="file.content">{{ file.content.length }} 字</small></button>
        <button :disabled="!!busy" :aria-label="'移除'+file.name" @click="remove(i)"><X/></button>
      </span>
    </div>
    <div class="workspace">
      <article>
        <template v-if="content === null">
          <h2>新建教案</h2>
          <p>写下这节课想让学生解决的问题，或选一份教材。生成后，点击纸面即可修改。</p>
          <h3 v-if="drafts.length">最近草稿</h3>
          <button v-for="d in drafts.slice(0,4)" :key="d.id" class="draft-list" :disabled="!!busy" @click="open(d)">{{ d.title }}<small>{{ new Date(d.updatedAt).toLocaleDateString() }}</small></button>
        </template>
        <template v-else>
          <nav>
            <button v-for="(label,i) in ['教案纸','纯文本']" :key="label" :class="{active:plain === !!i}" :disabled="!!busy" @click="plain = !!i; revision = null">{{ label }}</button>
          </nav>
          <input v-model="title" class="title" aria-label="教案标题" :readonly="!!busy">
          <textarea v-if="plain" v-model="content" v-grow aria-label="Markdown 正文" :readonly="!!busy"></textarea>
          <section v-for="(part,i) in paper.parts" v-else :key="i" :class="{step:part.step}">
            <div v-if="part.level" class="head">
              <input :value="part.name" aria-label="章节或环节名" :readonly="!!busy" @input="replace(part.titleStart,part.titleStart+part.name.length,$event.target.value)">
              <small v-if="part.process">共 {{ paper.total }} 分钟 / 计划 {{ form.durationMinutes }} 分钟
                <em v-if="delta">{{ delta > 0 ? '超出' : '还差' }} {{ Math.abs(delta) }} 分钟</em>
              </small>
              <template v-if="part.step">
                <small>{{ part.range }}</small>
                <div class="minutes">
                  <button :disabled="!!busy || part.minutes <= 1" aria-label="减少一分钟" @click="adjust(part,part.minutes-1)">−</button>
                  {{ part.minutes }} 分钟
                  <button :disabled="!!busy" aria-label="增加一分钟" @click="adjust(part,part.minutes+1)">+</button>
                </div>
              </template>
            </div>
            <div class="body">
              <button v-if="part.body.trim() || part.process" class="rewrite" :disabled="!!busy" @click="revise(part,i)">改这一步</button>
              <textarea v-if="editing?.i === i" v-grow v-focus :value="editing.text" aria-label="正文"
                @input="updateBody($event.target.value)" @blur="editing = null"></textarea>
              <div v-else-if="part.body.trim() || !part.process" class="prose markdown" tabindex="0"
                @click="edit(part,i)" @keydown.enter="edit(part,i)" v-html="markdown(part.body)"></div>
              <div v-if="revision?.i === i" class="revision">
                <input v-model="revision.instruction" v-focus :disabled="!!busy" maxlength="1000" placeholder="这一步怎么改？" @input="revision.preview = ''" @keydown.enter="run('revise')">
                <button v-for="word in ['加互动','更易懂','缩时间']" :key="word" :disabled="!!busy" @click="revision.instruction = word; revision.preview = ''">{{ word }}</button>
                <button :disabled="!!busy" @click="run('revise')">{{ busy === 'revise' ? '改写中…' : '预览改写' }}</button>
                <div v-if="revision.preview" class="prose markdown" v-html="markdown(revision.preview)"></div>
                <button v-if="revision.preview" class="button primary" @click="replace(part.start,part.start+revision.original.length,revision.preview)">替换这一步</button>
                <button :disabled="!!busy" @click="revision = null">保留原样</button>
              </div>
            </div>
          </section>
        </template>
      </article>
      <aside v-if="source >= 0">
        <header>参考资料<span class="space"></span><button aria-label="收起参考资料" @click="source = -1"><X/></button></header>
        <p v-if="!sources.length">还没有导入资料</p>
        <button v-for="(file,i) in sources" :key="i" :class="{active:source===i}" @click="source=i">{{ file.name }}</button>
        <p>{{ sources[source]?.content }}</p>
      </aside>
    </div>
    <dialog ref="history" class="modal">
      <header>历史草稿<span class="space"></span><button aria-label="关闭" @click="history.close()"><X/></button></header>
      <p v-if="!drafts.length">暂无保存的草稿</p>
      <button v-for="d in drafts" :key="d.id" class="draft-list" @click="open(d)">{{ d.title }}<small>{{ new Date(d.updatedAt).toLocaleString() }}</small></button>
    </dialog>
    <ChatKnowledge v-if="library" @close="library = false" @select="form.referenceLibrary = $event" @changed="changed"/>
  </section>
</template>
<style scoped>
.lesson {max-width:1280px}
header,.idea,.files,.files span,.head,.minutes,nav {display:flex;align-items:center;flex-wrap:wrap;gap:6px}
h1 {font-size:21px;margin-right:10px}
.space {flex:1}
header i {height:18px;border-left:1px solid var(--line);margin:0 6px}
button:not(.primary),select {display:inline-flex;align-items:center;gap:5px;color:var(--sub);border:none;background:none;padding:7px;font-size:13px;border-radius:5px}
button:not(.primary):enabled:hover,button.active {background:var(--accent);color:var(--brand)}
button svg {width:16px;height:16px}
.idea {background:white;border:1px solid var(--line);border-radius:9px;margin-top:20px;padding:9px 12px}
textarea,input {width:100%;min-width:0;border:0;background:none;color:inherit;padding:4px;line-height:1.8}
textarea {display:block;resize:vertical;font-size:15px}
.idea textarea {flex:1 1 310px;max-height:28vh}
.files {margin:6px 0 16px}
.files span,button {max-width:100%;overflow-wrap:anywhere}
.files button {padding:4px;font-size:12px}
.workspace {display:flex;align-items:flex-start;gap:16px}
article,aside {background:white;border:1px solid var(--line);border-radius:4px}
article {flex:1;min-width:0;max-width:960px;margin:auto;min-height:65vh;padding:36px clamp(20px,5vw,78px) 90px}
aside {width:31%;position:sticky;top:80px;max-height:calc(100dvh - 100px);overflow:auto;padding:18px}
p {font-size:14px;color:var(--sub);line-height:1.9;margin:14px 0;white-space:pre-wrap;overflow-wrap:anywhere}
h3 {font-size:14px;margin-top:46px}
button.draft-list {display:flex;justify-content:space-between;border-bottom:1px solid var(--line);padding:14px 4px;text-align:left}
nav {border-bottom:1px solid var(--line);padding-bottom:10px}
.title {font-size:25px;font-weight:700;margin-top:18px}
article section {margin-top:24px;position:relative}
.head input {font-weight:650;font-size:18px;flex:1 1 175px}
small,.minutes {font-size:12px;color:var(--muted);font-weight:400}
em {font-style:normal;color:#946433}
.step {display:grid;grid-template-columns: minmax(135px,24%) minmax(0,1fr);gap:20px;border-top:1px solid var(--line);padding-top:16px}
.step .head {display:block}
.step input {font-size:15px}
.step small {padding-left:5px;font-variant-numeric:tabular-nums}
.body {min-width:0;overflow-wrap:anywhere}
.markdown {cursor:text;padding:5px;line-height:1.85;font-size:15px;overflow:auto}
.markdown:hover {background:#fafcfb}
button.rewrite {position:absolute;right:0;top:-16px;opacity:0;background:white;color:var(--brand);transition:opacity .15s}
.body:focus-within .rewrite,section:hover > .body .rewrite,.rewrite:focus {opacity:1}
.step .body {padding-top:4px}
.step button.rewrite {top:2px}
.markdown:empty {min-height:32px}
.markdown:empty::before {content:"点击填写";color:var(--muted)}
.revision {border-left:2px solid var(--brand);padding:8px;background:var(--surface)}
.revision input {background:white;font-size:14px}
@media(max-width:900px),(hover:none) {
  button.rewrite {position:static;opacity:.85;padding:4px}
  .step {display:block}
  .step .head {display:flex}
  aside {position:fixed;right:0;top:0;width:min(90%,380px);height:100dvh;max-height:none;z-index:12;box-shadow:var(--shadow)}
  .step button.rewrite {top:auto}
  article {padding:20px}
  .idea textarea {flex-basis:100%}
}
</style>
