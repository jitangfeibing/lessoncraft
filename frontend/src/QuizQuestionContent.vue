<script setup>
import { computed, reactive, ref, watch } from 'vue'
import { fetchQuizImage } from './quizClient.js'
import { tagLabels } from './quizPaper.js'
import QuizRichText from './QuizRichText.vue'

const props = defineProps({ question:Object, reveal:Boolean, editing:Boolean })
const labels = computed(() => tagLabels(props.question.knowledgePoints))
const composite = computed(() => props.question.type === 'composite')
const essay = computed(() => props.question.type === 'essay')
const subQuestions = computed(() => /(?<![A-Za-z0-9])[（(]\s*[1-9]\d*\s*[）)]/.test(props.question.stem)
  && !composite.value ? [] : props.question.subQuestions || [])
defineEmits(['remove-image'])
const urls = ref(new Map())
const failed = ref(false)
const fields = computed(() => props.reveal ? ['images','explanationImages'] : ['images'])
watch(() => fields.value.flatMap(key => props.question[key]), (assets, _, cleanup) => {
  const controller = new AbortController()
  const loaded = reactive(new Map())
  urls.value = loaded
  failed.value = false
  cleanup(() => {
    controller.abort()
    loaded.forEach(url => URL.revokeObjectURL(url))
  })
  for (const asset of new Set(assets)) {
    fetchQuizImage(asset, controller.signal).then(blob => {
      if (!controller.signal.aborted) loaded.set(asset, URL.createObjectURL(blob))
    }).catch(() => { if (!controller.signal.aborted) failed.value = true })
  }
}, { immediate:true })

function extraImages(key) {
  const q = props.question
  const parts = key === 'images'
    ? [q.stem, ...q.options, ...subQuestions.value.flatMap(p => [p.stem || p, ...(p.options || [])])]
    : composite.value ? subQuestions.value.flatMap(p => [...p.answers, p.explanation]) : [...q.answers, q.explanation]
  const markers = Array.from(parts.join('\n').matchAll(/!\[[^\]]*\]\(([^)]+)\)/g), m => m[1].split('/').pop())
  return q[key].filter(asset => !markers.includes(asset))
}
</script>

<template>
  <div class="question-body">
    <template v-if="editing">
      <div v-for="key in fields" :key="key" class="photos">
        <div v-for="asset in question[key]" :key="asset">
          <img v-if="urls.get(asset)" :src="urls.get(asset)" alt="配图">
          <button class="button small" type="button" @click="$emit('remove-image', key, asset)">移除{{ key === 'images' ? '题干图' : '解析图' }}</button>
        </div>
      </div>
    </template>
    <template v-else>
      <div :class="{ material:composite }">
        <QuizRichText :text="question.stem" :urls="urls"/>
        <template v-for="asset in extraImages('images')" :key="asset">
          <img v-if="urls.get(asset)" :src="urls.get(asset)" alt="题干配图">
        </template>
      </div>
      <div v-for="(option, i) in question.options" :key="i" class="line">
        <span>{{ 'ABCDEF'[i] }}.</span><QuizRichText :text="option" :urls="urls"/>
      </div>
      <template v-for="(part, i) in subQuestions" :key="i">
        <div v-if="composite" class="part">
          <div class="line"><b>（{{ i + 1 }}）{{ part.score }} 分</b><QuizRichText :text="part.stem" :urls="urls"/></div>
          <div v-for="(option, j) in part.options" :key="j" class="line">
            <span>{{ 'ABCDEF'[j] }}.</span><QuizRichText :text="option" :urls="urls"/>
          </div>
          <div v-if="reveal" class="solution">
            <div class="line"><b>【答案】</b><QuizRichText :text="part.answers.join('、') || '待补充'" :urls="urls"/></div>
            <div class="line"><b>【解析】</b><QuizRichText :text="part.explanation || '待补充'" :urls="urls"/></div>
          </div>
        </div>
        <QuizRichText v-else-if="!essay" :text="typeof part === 'string' ? part : part.stem" :urls="urls"/>
      </template>
      <div v-if="reveal" class="solution">
        <template v-if="essay">
          <b>【审题与解析】</b><QuizRichText :text="question.explanation || '待补充'" :urls="urls"/>
          <div class="part"><b>【参考范文】</b><QuizRichText :text="question.answers.join('\n\n') || '待补充'" :urls="urls"/></div>
        </template>
        <template v-else-if="!composite">
          <div class="line"><b>【答案】</b><QuizRichText :text="question.answers.join('、') || '待补充'" :urls="urls"/></div>
          <div class="line"><b>【解析】</b><QuizRichText :text="question.explanation || '待补充'" :urls="urls"/></div>
        </template>
        <template v-for="asset in extraImages('explanationImages')" :key="asset">
          <img v-if="urls.get(asset)" :src="urls.get(asset)" alt="解析配图">
        </template>
        <div class="points"><b>【知识点】</b>
          <span v-for="tag in labels" :key="tag">{{ tag }}</span>
          <template v-if="!labels.length">待补充</template>
        </div>
      </div>
    </template>
    <p v-if="failed" class="danger-text">部分配图加载失败</p>
  </div>
</template>

<style scoped>
.question-body{font-size:15px;min-width:0;line-height:1.85;overflow-wrap:anywhere}
.material{background:var(--surface);padding:14px 18px;border-radius:10px}
.material :deep(table){width:100%;table-layout:fixed}
.material :deep(td),.material :deep(th){padding:5px}
.part{margin-top:16px}
.part + .part{border-top:1px solid var(--line);padding-top:12px}
.line{display:grid;grid-template-columns:auto minmax(0,1fr);gap:6px;margin-top:4px}
.solution{background:var(--surface);border-radius:9px;padding:8px 10px;margin-top:12px;font-size:14px}
b{color:var(--brand)}
img{display:block;max-width:100%;height:auto;object-fit:contain;margin:8px auto}
.points,.photos{display:flex;align-items:center;flex-wrap:wrap;gap:6px}
.points{margin-top:6px}
.points span{background:var(--accent);border-radius:6px;padding:1px 7px;font-size:12px}
.photos img{max-height:280px}
</style>
