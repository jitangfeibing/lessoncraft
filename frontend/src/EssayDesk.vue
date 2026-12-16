<script setup>
import { computed, onMounted, onUnmounted, ref } from 'vue'
import { api, exportFile, extract, markdown, notify } from './client'
import DraftPicker from './DraftPicker.vue'

const newForm = () => ({
  title: '', grade: '七年级', score: 60, requirements: '', preferences: '',
  article: '', fileName: '', criteria: [], review: null, confirmed: false,
})
const form = ref(newForm())
const drafts = ref([])
const busy = ref('')
const id = ref('')
const photo = ref('')
const content = ref('')
const legacy = ref('')
const rubricTotal = computed(() => form.value.criteria.reduce((sum, item) => sum + Number(item.maxScore), 0))
const total = computed(() => form.value.review?.assessments.reduce((sum, item) => sum + Number(item.score), 0))

async function run(action, work) {
  if (busy.value) return
  busy.value = action
  try { await work() }
  catch (error) { notify(error.message) }
  finally { busy.value = '' }
}
onMounted(() => run('load', async () => { drafts.value = await api('/drafts/essay') }))
onUnmounted(clearPhoto)

function clearPhoto() {
  if (photo.value) URL.revokeObjectURL(photo.value)
  photo.value = ''
}
function sourceChanged() {
  form.value.review = null
  form.value.confirmed = false
}
function open(draft) {
  const { rubric, ...data } = draft.data || {}
  clearPhoto()
  form.value = { ...newForm(), ...data }
  id.value = draft.id
  content.value = draft.content
  legacy.value = Array.isArray(data.criteria) ? '' : draft.content
}
function reset(sample = false) {
  clearPhoto()
  form.value = newForm()
  id.value = ''
  content.value = ''
  legacy.value = ''
  if (sample) Object.assign(form.value, {
    title: '校园里的春天', requirements: '按观察顺序描写一处校园景物，用动作或感官细节表现季节变化。',
    article: '下课铃一响，我跑向操场。昨夜下过小雨，玉兰的花瓣上停着水珠。我轻轻扶住枝条，水珠便排着队滚到叶尖，落进泥里。回教室时，我在窗台上放了一片湿漉漉的花瓣。原来春天也有自己的脚步声。',
  })
}
function generateRubric() {
  run('rubric', async () => {
    const {title, grade, score, requirements, preferences} = form.value
    const result = await api('/generate/rubric', {method: 'POST', body: {title, grade, score, requirements, preferences}})
    form.value.criteria = result.criteria
    sourceChanged()
  })
}
function addCriterion() {
  form.value.criteria.push({name: '', maxScore: 1, standard: ''})
  sourceChanged()
}
function removeCriterion(index) {
  form.value.criteria.splice(index, 1)
  sourceChanged()
}
function importArticle(event) {
  const file = event.target.files[0]
  event.target.value = ''
  if (!file) return
  if (file.size > 10 * 1024 * 1024) return notify('附件上限 10 MB')
  clearPhoto()
  if (/\.(png|jpe?g)$/i.test(file.name)) photo.value = URL.createObjectURL(file)
  run('ocr', async () => {
    form.value.article = await extract(file)
    form.value.fileName = file.name
    sourceChanged()
    notify('已提取文字，请对照原文校对')
  })
}
function assess() {
  run('assess', async () => {
    const result = await api('/generate/essay', {method: 'POST', body: form.value})
    form.value.review = result.review
    form.value.confirmed = false
    legacy.value = ''
  })
}
function save(confirm = form.value.confirmed) {
  run('save', async () => {
    const saved = await api('/drafts/essay', {method: 'POST', body: {
      id: id.value, title: form.value.title, data: {...form.value, confirmed: confirm},
    }})
    id.value = saved.id
    form.value = saved.data
    content.value = saved.content
    legacy.value = ''
    drafts.value = [saved, ...drafts.value.filter(draft => draft.id !== saved.id)]
    notify(confirm ? '已保存教师定稿' : '已保存草稿')
  })
}
function download() {
  run('export', () => exportFile('docx', {title: form.value.title, content: content.value}))
}
</script>

<template>
  <section class="page-content">
    <div class="page-heading">
      <div><h1>作文评阅</h1><p>制定量表，校对作文原文，审核分项评阅。</p></div>
      <div class="toolbar"><DraftPicker :drafts="drafts" :disabled="!!busy" @open="open"/>
        <button class="button" :disabled="!!busy" @click="reset()">新建</button>
        <button class="button" :disabled="!!busy" @click="reset(true)">填入示例</button>
      </div>
    </div>
    <div class="task-grid">
      <section class="panel task-form">
        <h2>题目与评分量表</h2>
        <fieldset class="task-fields" :disabled="!!busy">
          <label>作文题目<input v-model="form.title" maxlength="160" @input="sourceChanged"></label>
          <div class="field-grid">
            <label>年级<input v-model="form.grade" maxlength="30" @input="sourceChanged"></label>
            <label>作文满分<input v-model.number="form.score" type="number" min="3" max="100" @input="sourceChanged"></label>
          </div>
          <label>题目要求<textarea v-model="form.requirements" rows="3" maxlength="2500" @input="sourceChanged"/></label>
          <label>评阅偏好<input v-model="form.preferences" maxlength="1500" @input="sourceChanged"></label>
          <div class="toolbar">
            <button class="button primary" :disabled="!form.title.trim()" @click="generateRubric">{{ busy === 'rubric' ? '正在生成…' : '生成量表' }}</button>
            <button class="button" :disabled="form.criteria.length >= 8" @click="addCriterion">添加评分项</button>
            <span v-if="form.criteria.length" class="muted">量表满分 {{ rubricTotal }} / {{ form.score }}</span>
          </div>
          <div v-for="(item, index) in form.criteria" :key="index" class="task-item">
            <div class="field-grid">
              <label>评分项<input v-model="item.name" maxlength="160" @input="sourceChanged"></label>
              <label>分项满分<input v-model.number="item.maxScore" type="number" min="1" max="100" @input="sourceChanged"></label>
            </div>
            <label>评分标准<textarea v-model="item.standard" rows="3" maxlength="900" @input="sourceChanged"/></label>
            <button class="button small" @click="removeCriterion(index)">移除评分项</button>
          </div>
        </fieldset>
      </section>
      <section class="panel result">
        <h2>原文与评阅</h2>
        <fieldset class="task-fields" :disabled="!!busy">
          <label>导入原文或手写照片
            <input type="file" accept=".txt,.md,.pdf,.docx,.png,.jpg,.jpeg" @change="importArticle">
          </label>
          <p v-if="busy === 'ocr'" role="status">正在提取文字…</p>
          <img v-if="photo" class="task-source-image" :src="photo" alt="待校对的作文原图">
          <label>作文原文<textarea v-model="form.article" rows="7" maxlength="18000" @input="sourceChanged"/></label>
          <div class="toolbar">
            <button class="button primary" :disabled="!form.criteria.length || !form.article.trim()" @click="assess">{{ busy === 'assess' ? '正在评阅…' : '生成分项初评' }}</button>
            <button class="button" :disabled="!form.criteria.length" @click="save()">保存草稿</button>
          </div>
          <template v-if="form.review">
            <h3>{{ form.confirmed ? '教师定稿' : '待教师复核' }} · {{ total }} / {{ form.score }} 分</h3>
            <div v-for="(item, index) in form.review.assessments" :key="index" class="task-item" @input="form.confirmed = false">
              <h4>{{ form.criteria[index].name }}</h4>
              <label>得分（满分 {{ form.criteria[index].maxScore }}）
                <input v-model.number="item.score" type="number" min="0" :max="form.criteria[index].maxScore">
              </label>
              <label>原文摘录<textarea v-model="item.evidence" rows="2" maxlength="360"/></label>
              <label>分项反馈<textarea v-model="item.feedback" rows="2" maxlength="160"/></label>
            </div>
            <label>总评<textarea v-model="form.review.summary" rows="3" maxlength="1200" @input="form.confirmed = false"/></label>
            <div class="toolbar">
              <button class="button primary" @click="save(true)">确认并保存定稿</button>
              <button class="button" :disabled="!form.confirmed" @click="download">导出 Word</button>
            </div>
          </template>
          <div v-else-if="legacy" class="markdown">
            <h3>历史评阅稿</h3><div v-html="markdown(legacy)"/>
            <button class="button" @click="download">导出历史稿</button>
          </div>
        </fieldset>
      </section>
    </div>
  </section>
</template>
