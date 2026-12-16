<script setup>
import { computed, ref, nextTick } from 'vue'
import { ArrowUp, ArrowDown, Trash2, Save, Download, Pencil, ArrowLeftRight, Sparkles, Eye, EyeOff } from 'lucide-vue-next'
import { notify } from './client.js'
import { assembleQuizPaper, swapBankQuestion, generateQuestionVariant, enrichQuestion } from './quizClient.js'
import { totals, normalizeQuestion, moveQuestion, replaceQuestion, swapRequest, levels,
  sectionRequest, resizeSection, setSectionScore } from './quizPaper.js'
import QuizQuestionContent from './QuizQuestionContent.vue'
import QuizQuestionEditor from './QuizQuestionEditor.vue'

const props = defineProps({ paper:Object, form:Object, tagIndex:Map, busy:String })
const title = defineModel('title', { type:String })
const emit = defineEmits(['save','export','lock'])
const reveal = ref(true)
const includeStem = ref(true)
const active = ref(null)
const operation = ref('')
const instruction = ref('')
const candidates = ref([])
const candidate = computed(() => candidates.value[0])
const loading = ref(false)
const target = ref(0)
const before = ref(null)
const maxCount = computed(() => 100 - props.paper.groups.reduce((n, g) => n + (g === active.value ? 0 : g.count), 0))
const sections = computed(() => {
  let offset = 1
  return props.paper.groups.map(group => {
    const start = offset
    offset += group.questions.length
    return { group, start, score:totals(group.questions).score }
  })
})
const sum = computed(() => totals(props.paper.groups.flatMap(group => group.questions)))

function begin(question, action) {
  active.value = question
  operation.value = action
  instruction.value = ''
  candidates.value = []
  emit('lock', !!question)
}
function cancel() {
  begin(null, '')
}
async function tune(group, event) {
  const header = event.currentTarget.closest('header')
  begin(group, 'structure')
  target.value = group.count
  before.value = { score:group.score, difficulty:group.difficulty,
    scores:group.questions.map(q => ({ score:q.score, subQuestions:q.subQuestions })) }
  await nextTick()
  const popup = header.querySelector('.tune')
  popup?.focus({ preventScroll:true })
  popup?.scrollIntoView({ block:'nearest' })
}
function discard(group) {
  if (loading.value) return
  group.score = before.value.score
  group.difficulty = before.value.difficulty
  group.questions.forEach((q, i) => Object.assign(q, before.value.scores[i]))
  cancel()
}
async function applyStructure(group, fill = false) {
  if (loading.value) return
  if (fill) begin(group, 'fill')
  const count = fill ? group.count : target.value
  loading.value = true
  try {
    let additions = []
    if (fill || count > group.count) {
      const request = sectionRequest(props.paper, props.form, group, count, fill, props.tagIndex)
      additions = (await assembleQuizPaper(request)).questions
    }
    const previous = group.questions.length
    resizeSection(props.paper, group, count, additions)
    if (fill && previous === group.questions.length) notify('未补到新题，请稍后重试')
    cancel()
  } catch (error) {
    notify(error.message)
    if (fill) cancel()
  } finally { loading.value = false }
}
function adopt(group, index, candidate) {
  replaceQuestion(group, index, candidate)
  if (group.questions.every(q => q.score === group.questions[0].score)) group.score = group.questions[0].score
  cancel()
}
function remove(group, index) {
  group.questions.splice(index, 1)
  group.count--
  if (!group.count) props.paper.groups.splice(props.paper.groups.indexOf(group), 1)
  cancel()
}

async function request(group, index, action) {
  const question = group.questions[index]
  if (action !== 'variant') begin(question, action)
  loading.value = true
  candidates.value = []
  try {
    if (action === 'swap') {
      const { items } = await swapBankQuestion(swapRequest(props.paper, question, props.tagIndex))
      candidates.value = items.slice(0, 5).map(item => normalizeQuestion(item, question))
      return
    }
    const result = action === 'variant'
      ? await generateQuestionVariant(question, instruction.value.trim())
      : await enrichQuestion(question)
    if (!result.applied) {
      notify('模型未生成新内容，已保留当前题目')
      cancel()
    } else if (action === 'variant') {
      candidates.value = [normalizeQuestion(result.question, question)]
    } else {
      adopt(group, index, result.question)
      reveal.value = true
    }
  } catch (error) {
    notify(error.message)
    if (action !== 'variant') cancel()
  } finally { loading.value = false }
}
</script>

<template>
  <section class="panel quiz-preview" aria-label="教师整卷预览">
    <fieldset class="task-fields tools" :disabled="!!busy || !!active">
      <div class="toolbar">
        <h2>教师预览</h2><strong>共 {{ sum.count }} 题 · 满分 {{ sum.score }} 分</strong>
        <button class="button small" :aria-pressed="reveal" @click="reveal = !reveal">
          <component :is="reveal ? EyeOff : Eye" :size="15"/>{{ reveal ? '隐藏' : '显示' }}答案解析与知识点
        </button>
      </div>
      <input v-model="title" aria-label="编辑试卷标题" maxlength="160" placeholder="输入试卷标题">
      <div class="toolbar">
        <button class="button small" :disabled="!title.trim()" @click="emit('save')"><Save :size="14"/>保存草稿</button>
        <button class="button small primary" :disabled="!sum.count || !title.trim()" @click="emit('export', true, true)"><Download :size="14"/>导出学生版 Word 试卷</button>
        <button class="button small" :disabled="!sum.count || !title.trim()" @click="emit('export', false, includeStem)"><Download :size="14"/>导出教师版 Word 答案</button>
        <label class="check"><input v-model="includeStem" type="checkbox">教师版附原题干</label>
      </div>
    </fieldset>
    <section v-for="({ group, start, score }, g) in sections" :key="g">
      <header><b>{{ '一二三四五六七八九十'[g] || g + 1 }}、{{ group.title }}</b>
        <button class="metric" :disabled="!!busy || !!active" :aria-label="'调整' + group.title + '结构'" @click="tune(group, $event)">
          {{ group.questions.length }} 题<span v-if="group.questions.every(q => q.score === group.score)"> × {{ group.score }} 分</span> · {{ score }} 分 ▾
        </button>
        <template v-if="active === group && operation === 'structure'">
          <div class="shield" @click="discard(group)"/>
          <fieldset class="tune task-fields" role="dialog" aria-label="调整大题" tabindex="-1" :disabled="loading" @keydown.esc="discard(group)">
            <div>题量
              <button class="icon-btn" aria-label="减少题量" :disabled="target <= 1" @click="target--">−</button>
              <output>{{ target }}</output>
              <button class="icon-btn" aria-label="增加题量" :disabled="target >= maxCount" @click="target++">＋</button>
            </div>
            <div>每题分值
              <button class="icon-btn" aria-label="减少分值" :disabled="group.score <= 1 || group.questions.some(q => q.type === 'composite' && group.score <= q.subQuestions.length)" @click="setSectionScore(group, group.score - 1)">−</button>
              <output>{{ group.score }}</output>
              <button class="icon-btn" aria-label="增加分值" :disabled="group.score >= 1000" @click="setSectionScore(group, group.score + 1)">＋</button>
            </div>
            <label>加题难度<select v-model="group.difficulty"><option value="">由浅入深</option><option v-for="level in levels" :key="level">{{ level }}</option></select></label>
            <p v-if="target < group.questions.length" class="danger-text">将移除本大题末尾 {{ group.questions.length - target }} 道题</p>
            <div class="buttons">
              <button class="button small" @click="discard(group)">取消</button>
              <button class="button small" :class="target < group.questions.length ? 'danger' : 'primary'" @click="applyStructure(group)">
                {{ loading ? '加题中…' : target < group.questions.length ? '确认移除' : '完成' }}
              </button>
            </div>
          </fieldset>
        </template>
      </header>
      <div v-if="group.count > group.questions.length" class="gap">
        还差 {{ group.count - group.questions.length }} 道题
        <button class="button bare small" :disabled="!!busy || !!active" @click="applyStructure(group, true)">
          {{ active === group && operation === 'fill' ? '正在补题…' : '帮我补出新题' }}
        </button>
      </div>
      <article v-for="(q, index) in group.questions" :key="index">
        <div class="meta">
          <b>{{ start + index }}.</b><span>{{ q.score }} 分 · {{ q.difficulty }}</span>
        </div>
        <QuizQuestionContent v-if="active !== q || (operation !== 'edit' && !(operation === 'variant' && candidates.length))" :question="q" :reveal="reveal"/>
        <fieldset v-if="active !== q" class="toolbar actions" :disabled="!!busy || !!active">
          <button class="button small" @click="begin(q, 'edit')"><Pencil :size="13"/>编辑</button>
          <button class="button small" @click="request(group, index, 'swap')"><ArrowLeftRight :size="13"/>换一题</button>
          <button class="button small" @click="begin(q, 'variant')"><Sparkles :size="13"/>AI 变式</button>
          <button v-if="q.needsExplanation || !q.explanation.trim()" class="button small" @click="request(group, index, 'enrich')">补解析</button>
          <div class="order">
            <button class="icon-btn" aria-label="上移" title="上移" :disabled="!index" @click="moveQuestion(group, index, -1)"><ArrowUp :size="16"/></button>
            <button class="icon-btn" aria-label="下移" title="下移" :disabled="index === group.questions.length - 1" @click="moveQuestion(group, index, 1)"><ArrowDown :size="16"/></button>
            <button class="icon-btn danger-text" aria-label="删除" title="删除" @click="begin(q, 'delete')"><Trash2 :size="15"/></button>
          </div>
        </fieldset>
        <QuizQuestionEditor v-else-if="operation === 'edit'" :question="q" @apply="adopt(group, index, $event)" @cancel="cancel"/>
        <fieldset v-else class="task-fields candidate" :disabled="loading">
          <div v-if="operation === 'delete'" class="toolbar">
            确认删除第 {{ start + index }} 题？
            <button class="button small danger" @click="remove(group, index)">确认删除</button>
          </div>
          <template v-if="operation === 'variant'">
            <label>变式要求<input v-model="instruction" maxlength="1000" placeholder="例如保图改数值、降低难度、换生活情境" @input="candidates = []"></label>
            <button class="button small" @click="request(group, index, 'variant')">生成变式</button>
            <div v-if="candidate" class="comparison">
              <div><h3>当前题目</h3><QuizQuestionContent :question="q" :reveal="reveal"/></div>
              <div>
                <h3>新变式</h3>
                <p v-if="candidate.variantRationale" class="rationale">改题思路：{{ candidate.variantRationale }}</p>
                <QuizQuestionContent :question="candidate" :reveal="reveal"/>
              </div>
            </div>
            <button v-if="candidate" class="button primary" @click="adopt(group, index, candidate)">采用</button>
          </template>
          <template v-if="operation === 'swap' && !loading">
            <p v-if="!candidates.length" class="muted">{{ q.knowledgePoints.length ? '暂无同考点的未入卷候选题' : '请先编辑本题，添加知识点后再换题。' }}</p>
            <div v-for="(item, i) in candidates" :key="i" class="task-item">
              <b>候选 {{ i + 1 }} · {{ item.difficulty }}</b>
              <QuizQuestionContent :question="item" :reveal="reveal"/>
              <button class="button small primary" @click="adopt(group, index, item)">采用替换</button>
            </div>
          </template>
          <p v-if="loading" role="status">{{ operation === 'swap' ? '正在查找候选题…' : operation === 'variant' ? '正在生成变式…' : '正在补充解析与知识点…' }}</p>
          <button v-else class="button small" @click="cancel">取消</button>
        </fieldset>
      </article>
    </section>
  </section>
</template>

<style scoped>
.quiz-preview{padding:0 clamp(14px,2vw,28px) 10px;container-type:inline-size}
.tools{margin:0;padding:18px 0;gap:10px;grid-template-columns:minmax(0,1fr)}
h2{font-size:17px}
strong,.meta b{color:var(--brand)}
.toolbar,.meta,header{font-size:13px}
.toolbar{gap:6px;flex-wrap:wrap}
.tools .toolbar:first-child{gap:10px}
.tools .toolbar:first-child button,.order{margin-left:auto}
.tools>input{text-align:center;font-size:19px;font-weight:700;background:white}
.tools .check{display:flex;align-items:center;font-size:12px;cursor:pointer}
.check input{width:auto;accent-color:var(--brand)}
header,.meta,.order{display:flex;align-items:center;flex-wrap:wrap}
header{position:relative;justify-content:space-between;background:var(--accent);padding:10px 13px;border-radius:8px;color:var(--brand)}
header b{font-size:15px}
.metric{border:0;background:none;padding:2px 0;white-space:nowrap}
.metric:hover{text-decoration:underline}
.shield{position:fixed;inset:0;z-index:11}
.tune{position:absolute;top:100%;right:0;width:min(266px,100%);margin:5px 0 0;z-index:12;background:white;color:var(--ink);border:1px solid var(--line);padding:16px;box-shadow:0 10px 36px #122e2226;border-radius:12px;scroll-margin:18px;outline:none}
.tune>div,.tune label{display:flex;align-items:center;gap:8px;font-weight:400}
.tune .icon-btn:first-child,.tune select{margin-left:auto}
.tune output{min-width:38px;text-align:center}
.tune select{width:116px;padding:7px}
.buttons{justify-content:flex-end}
.gap{font-size:13px;color:var(--sub);margin:6px 0}
.gap button{color:var(--brand)}
article{padding:18px 0}
article + article{border-top:1px dashed #d6e2d9}
.meta{gap:9px;margin-bottom:5px;color:var(--sub)}
.meta b{font-size:18px}
.actions{min-width:0;padding:0;border:none;margin:12px 0 0}
.order{gap:2px}
.candidate{border:1px solid var(--line);border-radius:10px;padding:12px;grid-template-columns:minmax(0,1fr);font-size:14px}
.candidate>.button{justify-self:start}
.comparison{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}
.comparison h3{font-size:14px;color:var(--brand);margin:0 0 8px}
.comparison>div{min-width:0}
.comparison :deep(img){max-height:480px;object-fit:contain}
.rationale{font-size:13px;color:var(--sub);margin-bottom:10px;white-space:pre-wrap;overflow-wrap:anywhere}
@container(max-width:680px){.comparison{grid-template-columns:minmax(0,1fr)}}
</style>
