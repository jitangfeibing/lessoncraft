<script setup>
import { ref } from 'vue'
import { editableQuestion, levels, totals, tagLabels, tagIndex, rawTags } from './quizPaper.js'
import { notify } from './client.js'
import { uploadQuizImage } from './quizClient.js'
import QuizQuestionContent from './QuizQuestionContent.vue'

const props = defineProps({ question:Object })
const emit = defineEmits(['apply','cancel'])
const edit = ref(editableQuestion(props.question))
const originalTags = tagIndex(edit.value.knowledgePoints)
const initialTags = [...originalTags.keys()].join('、')
const tags = ref(initialTags)
const uploading = ref(false)
const composite = edit.value.type === 'composite'
const essay = edit.value.type === 'essay'
const items = composite ? edit.value.subQuestions : [edit.value]
const choice = item => ['single','multiple'].includes(item.type)

async function upload(event, key) {
  const file = event.target.files[0]
  event.target.value = ''
  if (!file) return
  uploading.value = true
  try {
    const asset = await uploadQuizImage(file)
    if (!edit.value[key].includes(asset)) edit.value[key].push(asset)
  } catch (error) { notify(error.message) }
  finally { uploading.value = false }
}

function removeImage(key, asset) {
  const q = edit.value
  q[key] = q[key].filter(name => name !== asset)
  const strip = value => value.replace(/!\[[^\]]*\]\(([^)]+)\)/g, (marker, path) => path.split('/').pop() === asset ? '' : marker)
  if (key === 'images') {
    q.stem = strip(q.stem)
    q.options = q.options.map(strip)
    if (composite) {
      for (const part of items) {
        part.stem = strip(part.stem)
        part.options = part.options.map(strip)
      }
    } else q.subQuestions = q.subQuestions?.map(p => typeof p === 'string' ? strip(p) : { ...p, stem:strip(p.stem) })
  } else {
    for (const item of items) {
      item.answers = item.answers.map(strip)
      item.explanation = strip(item.explanation)
    }
  }
}

function validate(q) {
  const options = q.options.map(value => value.trim())
  const answers = q.answers.map(value => value.trim())
  if (!q.stem.trim() || !answers.length || answers.some(value => !value)) return '请填写完整的题干与答案'
  if (choice(q)) {
    if (options.length < 2 || options.some(value => !value) || new Set(options).size !== options.length)
      return '请填写至少两个不同的选项'
    if ((q.type === 'single' ? answers.length !== 1 : answers.length < 2) ||
        new Set(answers).size !== answers.length || answers.some(a => !/^[A-F]$/.test(a) || a.charCodeAt(0) - 65 >= options.length))
      return '请按选项填写正确答案，多个字母用顿号隔开'
  }
  Object.assign(q, { options, answers })
}

function apply() {
  const q = edit.value
  if (!q.stem.trim() || !items.length) return notify('请填写题干与小题')
  for (const item of items) {
    const error = validate(item)
    if (error) return notify(error)
  }
  if (composite) {
    q.score = totals(items).score
    q.answers = items.map((part, i) => (i + 1) + '. ' + part.answers.join('、'))
    q.explanation = items.map((part, i) => part.explanation.trim() ? (i + 1) + '. ' + part.explanation : '').filter(Boolean).join('\n')
  }
  const knowledgePoints = tags.value === initialTags ? q.knowledgePoints : rawTags(tagLabels(tags.value.split(/[,，、\n]/)), originalTags)
  emit('apply', { ...q, knowledgePoints, needsExplanation:items.some(item => !item.explanation.trim()) })
}
</script>

<template>
  <form @submit.prevent="apply">
    <fieldset class="task-fields" :disabled="uploading">
      <label>{{ composite ? '共享阅读材料' : essay ? '题目与写作要求' : '题干' }}<textarea v-model="edit.stem" :rows="composite ? 12 : 4" maxlength="18000" required/></label>
      <label v-for="(part, i) in composite ? [] : edit.subQuestions" :key="i">小问 {{ i + 1 }}
        <textarea v-if="typeof part === 'string'" v-model="edit.subQuestions[i]" rows="2"/>
        <textarea v-else v-model="part.stem" rows="2"/>
      </label>
      <div class="field-grid">
        <label v-if="composite">总分 {{ totals(items).score }} 分</label>
        <label v-else>分值<input v-model.number="edit.score" type="number" min="1" max="1000" required></label>
        <label>难度<select v-model="edit.difficulty"><option v-for="level in levels" :key="level">{{ level }}</option></select></label>
      </div>
      <div v-for="(item, index) in items" :key="index" class="task-fields" :class="{ part:composite }">
        <template v-if="composite">
          <label>第 {{ index + 1 }} 小题<textarea v-model="item.stem" rows="3" required maxlength="18000"/></label>
          <label>小题分值<input v-model.number="item.score" type="number" min="1" max="1000" required></label>
        </template>
        <template v-if="choice(item)">
          <label v-for="(_, i) in item.options" :key="i">选项 {{ 'ABCDEF'[i] }}
            <textarea v-model="item.options[i]" rows="2" maxlength="900" required/>
          </label>
          <div class="toolbar">
            <button class="button small" type="button" :disabled="item.options.length >= 6" @click="item.options.push('')">添加选项</button>
            <button class="button small" type="button" :disabled="item.options.length <= 2" @click="item.options.pop()">移除末项</button>
          </div>
        </template>
        <label v-if="item.type === 'judge'">答案<select v-model="item.answers[0]"><option>正确</option><option>错误</option></select></label>
        <label v-else-if="choice(item)">答案（多选用顿号隔开）
          <input :value="item.answers.join('、')" required @input="item.answers = $event.target.value.toUpperCase().split(/[、，,\s]+/)">
        </label>
        <template v-else>
          <label v-for="(_, i) in item.answers" :key="i">{{ essay ? "参考范文" : "答案 " + (i + 1) }}<textarea v-model="item.answers[i]" :rows="essay ? 10 : 2" maxlength="18000" required/></label>
          <div class="toolbar">
            <button class="button small" type="button" :disabled="item.answers.length >= 6" @click="item.answers.push('')">添加答案</button>
            <button class="button small" type="button" :disabled="item.answers.length <= 1" @click="item.answers.pop()">移除末项</button>
          </div>
        </template>
        <label>{{ essay ? "审题与解析" : "解析" }}<textarea v-model="item.explanation" rows="4" maxlength="18000"/></label>
      </div>
      <label>知识点（用顿号隔开）<input v-model="tags"></label>
      <div class="field-grid">
        <label>上传题干图<input type="file" accept="image/png,image/jpeg,image/webp" @change="upload($event, 'images')"></label>
        <label>上传解析图<input type="file" accept="image/png,image/jpeg,image/webp" @change="upload($event, 'explanationImages')"></label>
      </div>
      <QuizQuestionContent :question="edit" editing reveal @remove-image="removeImage"/>
      <div class="toolbar">
        <button class="button primary" type="submit">{{ uploading ? '上传中…' : '应用修改' }}</button>
        <button class="button" type="button" @click="emit('cancel')">取消</button>
      </div>
    </fieldset>
  </form>
</template>

<style scoped>
.part{border-top:1px solid var(--line);padding-top:14px}
</style>
