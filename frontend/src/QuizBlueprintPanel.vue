<script setup>
import { computed, ref, watch } from 'vue'
import { ArrowUp, Plus, X, BookOpen, FileUp, Check, ChevronDown } from 'lucide-vue-next'
import { types, grades, levels, scenes, templateSections, plannedSections, totals, scopeText, tagLabels, rawTags, tagIndex } from './quizPaper.js'
import { searchQuizBank } from './quizClient.js'
import ChatKnowledge from './ChatKnowledge.vue'

const props = defineProps({ form:Object, busy:String, facets:Object, tagIndex:Map, updating:Boolean })
const emit = defineEmits(['generate','extract'])
const reference = computed(() => props.form.mode === 'paper')
const materials = computed(() => props.form.mode === 'ai' && props.form.useMaterial)
const bank = computed(() => !reference.value && !materials.value)
const file = ref(null)
const fileError = computed(() => {
  if (!file.value) return ''
  if (!/\.docx$/i.test(file.value.name)) return '请选择 .docx 参考试卷'
  if (!file.value.size || file.value.size > 15 * 1024 * 1024) return '文件不能为空且不能超过 15 MB'
  return ''
})
const libraryOpen = ref(false)
const gradeOptions = computed(() => new Set([...(props.facets.grades?.length ? props.facets.grades : grades), props.form.grade]))
const dialog = ref(null)
const popup = ref('')
const keyword = ref('')
const selected = ref([])
const extraTags = ref(new Set())
const searching = ref(false)
const scopeIndex = computed(() => tagIndex([...props.tagIndex.values()].flat().concat([...extraTags.value])))
const tags = computed(() => [...scopeIndex.value.keys()].filter(tag => tag.includes(keyword.value.trim())))

// 仅在统计被截断时按关键词补查，避免首屏下载所有题目。
watch(keyword, (value, _, cleanup) => {
  const term = value.trim()
  searching.value = false
  if (!term || props.facets.knowledgePoints?.length !== 120) return
  const controller = new AbortController()
  const { signal } = controller
  searching.value = true
  const timer = setTimeout(async () => {
    const { subject, grade } = props.form
    try {
      let offset = 0
      while (!signal.aborted) {
        const { items, total } = await searchQuizBank({ subject, grade, keyword:term, limit:100, offset }, signal)
        if (signal.aborted || !items.length) break
        for (const item of items) for (const tag of item.knowledgePoints) {
          if (tag.includes(term)) extraTags.value.add(tag)
        }
        offset += items.length
        if (offset >= total) break
      }
    } catch {
      // 查询失败仍可从现有年级统计选择。
    } finally { if (!signal.aborted) searching.value = false }
  }, 350)
  cleanup(() => { clearTimeout(timer); controller.abort() })
})
const rows = computed(() => plannedSections(props.form))
const sum = computed(() => totals(rows.value))
const limit = computed(() => materials.value ? 20 : 100)
const valid = computed(() => reference.value ? !!file.value && !fileError.value :
  sum.value.count > 0 && sum.value.count <= limit.value &&
  rows.value.every(row => Number.isInteger(row.count) && row.count >= (materials.value ? 0 : 1) &&
    Number.isInteger(row.score) && row.score > 0 && row.score <= 1000))
const structure = computed(() => rows.value.filter(row => row.count).map(row => (row.title || types[row.type]) + ' ' + row.count + ' 道').join(' · '))

function switchMode(mode) {
  props.form.mode = mode
  props.form.useMaterial = mode === 'ai'
  if (mode === 'bank' && props.facets.grades?.length && !props.facets.grades.includes(props.form.grade)) {
    props.form.grade = props.facets.grades[0]
    props.form.knowledgePoints = []
  }
  file.value = null
}
function chooseScene(scene) {
  props.form.scene = scene
  props.form.sections = templateSections(scene, props.form.subject)
}
function changeSubject() {
  props.form.knowledgePoints = []
  keyword.value = ''
  extraTags.value.clear()
  chooseScene(props.form.scene)
}
function show(name) {
  popup.value = name
  keyword.value = ''
  extraTags.value.clear()
  selected.value = tagLabels(props.form.knowledgePoints)
  dialog.value.showModal()
}
function finish() {
  if (popup.value === '考查范围') props.form.knowledgePoints = rawTags(selected.value, scopeIndex.value)
  dialog.value.close()
}
function changeLibrary(id, document) {
  if (props.form.referenceLibrary?.documentId === id) {
    if (document?.published) props.form.referenceLibrary.label = document.fileName
    else props.form.referenceLibrary = null
  }
}
function loadFile(event) {
  const item = event.target.files[0]
  event.target.value = ''
  if (!item) return
  if (reference.value) file.value = item
  else emit('extract', item)
}
</script>

<template>
  <fieldset class="blueprint" :class="{ updating }" :disabled="!!busy">
    <div class="panel card">
      <h2>{{ reference ? '上传参考卷仿出' : materials ? '按讲义或要求出题' : '这次想考什么？' }}</h2>
      <div class="switches">
        <select v-if="reference" v-model="form.referenceGrade" aria-label="年级">
          <option value="">从原卷识别年级</option><option v-for="grade in grades" :key="grade">{{ grade }}</option>
        </select>
        <template v-else>
          <input v-if="materials" v-model="form.grade" aria-label="年级" list="quiz-grades" maxlength="30" @input="form.knowledgePoints = []">
          <select v-else v-model="form.grade" aria-label="年级" @change="form.knowledgePoints = []">
            <option v-for="grade in gradeOptions" :key="grade">{{ grade }}</option>
          </select>
          <datalist id="quiz-grades"><option v-for="grade in grades" :key="grade">{{ grade }}</option></datalist>
        </template>
        <select v-model="form.subject" aria-label="学科" @change="changeSubject">
          <option v-for="name in new Set(['初中数学', '初中语文', form.subject, ...(facets.subjects || [])])" :key="name">{{ name }}</option>
        </select>
      </div>
      <template v-if="bank">
        <div class="scenes">
          <button v-for="(name, key) in scenes" :key="key" :aria-pressed="form.scene === key" @click="chooseScene(key)">{{ name }}</button>
        </div>
        <button class="summary" @click="show('考查范围')">
          <span>考查范围</span><span class="scope">{{ scopeText(form) }}</span><b>修改 ›</b>
        </button>
      </template>
      <template v-else-if="reference">
        <label class="upload drop"><FileUp :size="26"/>{{ file?.name || '选择参考卷' }}
          <small :class="{ 'danger-text':fileError }">{{ fileError || 'Word · .docx · 15 MB 以内' }}</small>
          <input type="file" accept=".docx" aria-label="上传参考试卷" @change="loadFile">
        </label>
      </template>
      <div v-else class="task-fields material">
        <textarea v-model="form.notes" aria-label="出题要求" placeholder="一句话说说想考什么" rows="2" maxlength="2000"/>
        <textarea v-model="form.material" aria-label="讲义资料" placeholder="粘贴讲义或上传资料" rows="4" maxlength="18000"/>
        <div class="toolbar">
          <label class="button small upload"><FileUp :size="15"/>{{ busy === 'extract' ? '提取中…' : '上传讲义' }}
            <input type="file" accept=".docx,.pdf,.txt,.md" @change="loadFile">
          </label>
          <button class="button small" @click="libraryOpen = true"><BookOpen :size="15"/>资料库</button>
          <button v-if="form.referenceLibrary" class="link" @click="form.referenceLibrary = null">{{ form.referenceLibrary.label }} ×</button>
        </div>
      </div>
      <button v-if="!reference" class="summary structure" @click="show('调整结构')">
        <span>{{ structure }}</span>
        <small v-if="valid">共 {{ sum.count }} 题 · {{ sum.score }} 分</small>
        <small v-else class="danger-text">请核对题量和分值</small>
        <b>调整结构 ›</b>
      </button>
      <footer>
        <select v-if="reference" v-model="form.strategy" aria-label="仿出方式">
          <option value="bank_first">优先从题库换题</option><option value="variant_all">逐题改编</option>
        </select>
        <select v-else-if="bank" v-model="form.mode" aria-label="出卷方式">
          <option value="bank">从题库选题</option><option value="variant">照着题库题目改编</option>
          <option v-if="form.mode === 'ai'" value="ai">按知识点出题</option>
        </select>
        <button v-if="bank || (reference && form.strategy === 'bank_first')" class="link" @click="show('更多')">更多<ChevronDown :size="13"/></button>
        <button class="button primary generate" :disabled="!valid" @click="emit('generate', file)">
          {{ busy === 'generate' ? '生成中…' : updating ? '重新生成试卷' : '生成试卷' }}
        </button>
      </footer>
    </div>
    <nav>
      <button v-if="!bank" class="link" @click="switchMode('bank')">返回题库出题</button>
      <button v-if="!reference" class="link" @click="switchMode('paper')"><ArrowUp :size="15"/>上传参考卷仿出</button>
      <button v-if="!materials" class="link" @click="switchMode('ai')"><Plus :size="15"/>按讲义或要求出题</button>
    </nav>
    <dialog ref="dialog" :aria-label="popup" :class="{ compact:popup === '更多' }" @close="keyword = ''" @click.self="dialog.close()">
      <div class="task-fields sheet">
        <header><h3>{{ popup }}</h3><button class="icon-btn" aria-label="关闭" @click="dialog.close()"><X :size="16"/></button></header>
        <template v-if="popup === '考查范围'">
          <input v-model="keyword" type="search" autofocus aria-label="搜索知识点" placeholder="搜索知识点">
          <div class="list">
            <button v-for="tag in tags" :key="tag" :aria-pressed="selected.includes(tag)"
              @click="selected.includes(tag) ? selected.splice(selected.indexOf(tag), 1) : selected.push(tag)">
              {{ tag }}<Check v-if="selected.includes(tag)" :size="16"/>
            </button>
            <p v-if="searching" class="muted" role="status">搜索中…</p>
            <p v-else-if="!tags.length" class="muted">{{ facets.failed ? '题库暂时不可用' : keyword ? '没有匹配的知识点' : '暂无知识点' }}</p>
          </div>
        </template>
        <template v-else-if="popup === '调整结构'">
          <template v-if="materials">
            <label v-for="(name, type) in types" :key="type" class="pair">{{ name }}
              <input v-model.number="form.counts[type]" type="number" min="0" max="20">
            </label>
            <label class="pair">难度<select v-model="form.difficulty"><option v-for="level in levels" :key="level">{{ level }}</option></select></label>
          </template>
          <template v-else>
            <div class="row"><small>题型</small><small>题量</small><small>每题分值</small><small>难度</small></div>
            <div v-for="(row, i) in form.sections" :key="i" class="row">
              <select v-model="row.type" aria-label="题型" @change="row.title = types[row.type]"><option v-for="(name, type) in types" :key="type" :value="type">{{ type === row.type && row.title || name }}</option></select>
              <input v-model.number="row.count" aria-label="题量" type="number" min="1" max="100">
              <input v-model.number="row.score" aria-label="每题分值" type="number" min="1" max="1000">
              <select v-model="row.difficulty" aria-label="难度"><option value="">由浅入深</option><option v-for="level in levels" :key="level">{{ level }}</option></select>
              <button class="icon-btn" :disabled="form.sections.length === 1" aria-label="移除大题" @click="form.sections.splice(i,1)"><X :size="15"/></button>
            </div>
            <button class="link" @click="form.sections.push({type:'open', count:1, score:8, difficulty:''})">＋ 添加大题</button>
          </template>
        </template>
        <template v-else-if="popup === '更多'">
          <label v-if="!reference" class="check"><input v-model="form.fillGaps" type="checkbox">题库不够时允许出新题</label>
          <label class="check"><input v-model="form.enrichMissing" type="checkbox">补充缺少的解析</label>
        </template>
        <footer>
          <button v-if="popup === '考查范围'" class="link" @click="selected = []">{{ selected.length ? '清空已选 ' + selected.length + ' 项' : '全册综合' }}</button>
          <template v-if="popup === '调整结构'">
            <small v-if="valid">共 {{ sum.count }} 题 · {{ sum.score }} 分</small>
            <small v-else class="danger-text">请核对题量和分值，最多 {{ limit }} 题</small>
          </template>
          <button class="button primary" :disabled="popup === '调整结构' && !valid" @click="finish">完成</button>
        </footer>
      </div>
    </dialog>
    <ChatKnowledge v-if="libraryOpen" @close="libraryOpen = false" @select="form.referenceLibrary = $event" @changed="changeLibrary"/>
  </fieldset>
</template>

<style scoped>
.blueprint{width:min(100%,760px);min-width:0;margin:clamp(24px,10vh,120px) auto 0;padding:0;border:0;font-size:14px}
.updating{margin:0 auto;padding-bottom:20px}
.card{padding:clamp(24px,4vw,42px) clamp(18px,4vw,46px) 30px;border-radius:20px;box-shadow:0 14px 48px #1a463009}
h2{text-align:center;font-size:clamp(22px,2.4vw,28px);font-weight:550;letter-spacing:.03em}
.switches,nav,.link,footer,header,.summary,.list button{display:flex;align-items:center;gap:12px}
.switches,nav{justify-content:center}
.switches{margin:15px 0 30px;flex-wrap:wrap}
.switches select,.switches input,footer select{border:0;background:transparent;font-size:14px;color:var(--sub);padding:6px 4px;cursor:pointer}
.switches select,.switches input{background:#f5f8f5;border-radius:8px;padding:7px 10px}
.switches input{width:105px}
.scenes{display:grid;grid-template-columns:repeat(3,1fr);gap:4px;background:#f3f6f3;border-radius:12px;padding:4px;margin-bottom:16px}
.scenes button,.summary,.link,.list button{border:0;background:transparent}
.scenes button{padding:12px 1px;border-radius:9px;color:var(--sub);font-size:15px}
.scenes button[aria-pressed=true]{background:white;color:var(--brand);font-weight:650;box-shadow:0 2px 6px #153d2712}
.summary{width:100%;min-height:64px;padding:14px 3px;text-align:left;line-height:1.7}
.scope{margin-left:12px;white-space:nowrap;text-overflow:ellipsis;overflow:hidden;color:var(--sub)}
.summary b,.summary:not(.structure)>span:first-child{white-space:nowrap}
.summary b{color:var(--brand);font-size:13px;font-weight:500;margin-left:auto}
.structure,footer{border-top:1px solid var(--line)}
.structure small{margin-left:auto;white-space:nowrap}
.structure b{margin-left:6px}
small{color:var(--muted);font-size:13px}
footer{padding-top:22px;flex-wrap:wrap}
footer .primary{margin-left:auto}
.generate{background:#205d43;padding:12px 32px;font-size:15px;border-radius:11px}
.link{padding:5px 0;color:var(--sub);gap:5px;font-size:13px;justify-self:start;overflow-wrap:anywhere}
.link:hover,.summary:hover,.scenes button:hover{color:var(--brand)}
nav{margin-top:18px;gap:20px}
nav button+button:before{content:'';height:14px;border-left:1px solid #d5dfd7;margin-right:15px}
.upload{position:relative;overflow:hidden;cursor:pointer}
.upload input{position:absolute;inset:0;opacity:0;cursor:pointer}
.upload:focus-within{outline:2px solid var(--brand)}
.drop,.material .upload,.sheet .check{display:flex;align-items:center}
.drop{flex-direction:column;gap:10px;padding:40px 12px;border:1px dashed #b5cdbd;border-radius:12px;color:var(--brand);margin-bottom:24px;overflow-wrap:anywhere}
.material{margin-bottom:22px}
dialog{width:min(540px,96vw);max-height:90dvh;border:0;border-radius:16px;padding:0;color:inherit;box-shadow:0 18px 70px #112e2424}
dialog::backdrop{background:#172a2238}
.compact{width:min(320px,94vw)}
.sheet{margin:0;padding:22px;gap:14px;grid-template-columns:minmax(0,1fr)}
.sheet footer{padding-top:14px}
header,.list button{justify-content:space-between}
h3{font-size:17px;margin:0}
.list{max-height:46dvh;overflow:auto;scrollbar-width:thin}
.list button{width:100%;padding:12px;text-align:left;line-height:1.6;overflow-wrap:anywhere;border-radius:7px}
.list button:hover{background:var(--surface)}
.list button[aria-pressed=true]{background:var(--accent);color:var(--brand)}
.row{display:grid;grid-template-columns:1.2fr .8fr .8fr 1.3fr 28px;align-items:center;gap:8px}
.row :is(input,select){padding:8px 4px;font-size:13px;min-width:0}
.sheet .pair{grid-template-columns:1fr 1fr;align-items:center}
.sheet .check{gap:10px;font-weight:400}
.check input{width:auto;accent-color:var(--brand)}
.danger-text{color:#a03838}
@media(max-width:680px){
  .blueprint{margin-top:18px}.updating{margin-top:0}
  .switches{margin-bottom:20px}.scenes button{font-size:14px}
  .structure{display:grid;grid-template-columns:1fr auto;gap:4px;font-size:13px}
  .structure span{grid-column:1/-1}.structure small{margin:0}
  .generate{width:100%}nav{gap:8px}nav button+button:before{margin-right:3px}
  .sheet{padding:12px}.row{gap:3px}.row :is(input,select),.row small{font-size:12px}
}
</style>
