<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { X } from 'lucide-vue-next'
import { api, notify, user } from './client'

const props = defineProps({students:Array, disabled:Boolean, loading:Boolean})
const model = defineModel({type:Object, required:true})
const emit = defineEmits(['changed','evidence'])
const terms = ref([])
const grade = ref('')
const classroom = ref('')
const preview = ref(null)
const checking = ref(false)
const error = ref('')
const setting = ref(null)
const saving = ref(false)
const settingError = ref('')
const names = {grades:'成绩',awards:'奖惩',behavior:'行为'}
const grades = computed(() => [...new Set(props.students.map(student => student.grade))].sort())
const classes = computed(() => [...new Set(props.students.filter(student => student.grade === grade.value)
  .map(student => student.className))].sort())
const candidates = computed(() => props.students.filter(student => student.className === classroom.value && student.grade === grade.value))
const currentTerm = computed(() => terms.value.find(item => item.term === model.value.term))

function clearPreview() {
  preview.value = null
  error.value = ''
  emit('evidence', null)
}
watch(() => model.value.term, clearPreview)
watch([() => model.value.studentId, () => props.students], ([id]) => {
  const student = props.students.find(item => item.id === id)
  if (student) {
    grade.value = student.grade
    classroom.value = student.className
  }
  clearPreview()
}, {immediate:true})

async function loadTerms() {
  terms.value = (await api('/comments/terms')).sort((a,b) => b.startDate.localeCompare(a.startDate))
}
onMounted(async () => {
  try { await loadTerms() }
  catch (failure) { error.value = failure.message }
})

function chooseGrade() {
  classroom.value = ''
  chooseClass()
}
function chooseClass() {
  model.value.studentId = ''
  emit('changed')
}
async function inspect() {
  const studentId = model.value.studentId
  const term = model.value.term
  clearPreview()
  checking.value = true
  try {
    const query = new URLSearchParams({studentId,term})
    const response = await api('/comments/evidence?' + query)
    if (model.value.studentId === studentId && model.value.term === term) {
      preview.value = response
      emit('evidence', response)
    }
  } catch (failure) { error.value = failure.message }
  finally { checking.value = false }
}

function openSettings() {
  settingError.value = ''
  setting.value = currentTerm.value ? {...currentTerm.value} : {term:'',startDate:'',endDate:''}
}
async function saveTerm() {
  saving.value = true
  settingError.value = ''
  try {
    const saved = await api('/comments/terms',{method:'POST',body:setting.value})
    await loadTerms()
    if (model.value.term !== saved.term) {
      model.value.term = saved.term
      emit('changed')
    }
    setting.value = null
    clearPreview()
    notify('学期日期已保存')
  } catch (failure) { settingError.value = failure.message }
  finally { saving.value = false }
}
function recordLabel(kind,row) {
  if (kind === 'grades') return [row.exam,row.subject,row.absent ? '缺考' : row.score ?? '—'].join(' · ')
  return [row.date,row.type,row.level,row.detail].filter(Boolean).join(' · ')
}
</script>

<template>
  <div>
    <div class="field-grid">
      <label class="field">学期
        <select v-model="model.term" :disabled="disabled || checking" @change="emit('changed')">
          <option value="">{{ terms.length ? '请选择学期' : '暂无已配置学期' }}</option>
          <option v-for="item in terms" :key="item.term">{{ item.term }}</option>
        </select>
      </label>
      <label class="field">年级
        <select v-model="grade" :disabled="disabled || checking || loading" @change="chooseGrade">
          <option value="">请选择年级</option><option v-for="item in grades" :key="item">{{ item }}</option>
        </select>
      </label>
      <label class="field">班级
        <select v-model="classroom" :disabled="disabled || checking || !grade" @change="chooseClass">
          <option value="">请选择班级</option><option v-for="item in classes" :key="item">{{ item }}</option>
        </select>
      </label>
      <label class="field">学生
        <select v-model="model.studentId" :disabled="disabled || checking || !classroom" @change="emit('changed')">
          <option value="">请选择学生</option>
          <option v-for="item in candidates" :key="item.id" :value="item.id">{{ item.name }} · {{ item.studentNo }}</option>
        </select>
      </label>
      <label class="field wide">教师补充观察
        <textarea v-model="model.notes" maxlength="3000" rows="3" :disabled="disabled"></textarea>
      </label>
    </div>
    <div class="toolbar comment-tools">
      <button type="button" class="button small" :disabled="disabled || checking || !model.studentId || !currentTerm" @click="inspect">{{ checking ? '读取中…' : '核对本学期依据' }}</button>
      <button v-if="user?.role === '管理员'" type="button" class="button small" :disabled="disabled || checking" @click="openSettings">设置学期日期</button>
    </div>
    <p v-if="error" role="alert" class="danger-text">{{ error }}</p>
    <section v-if="preview" class="comment-evidence" aria-label="本学期依据">
      <strong>本学期依据</strong>
      <p class="muted">{{ preview.startDate }} 至 {{ preview.endDate }}</p>
      <div v-for="(label,kind) in names" :key="kind">
        <strong>{{ label }}（{{ preview.records[kind].length }}）</strong>
        <p v-if="!preview.records[kind].length" class="muted">暂无可用的{{ label }}记录</p>
        <ul v-else><li v-for="(row,index) in preview.records[kind]" :key="index">{{ recordLabel(kind,row) }}</li></ul>
      </div>
    </section>
  </div>
  <Teleport to="body">
    <div v-if="setting" class="modal-backdrop" @click.self="!saving && (setting = null)">
      <form class="modal" role="dialog" aria-modal="true" aria-label="设置学期日期" @submit.prevent="saveTerm">
        <div class="panel-heading"><h2>设置学期日期</h2><button type="button" class="icon-btn" aria-label="关闭" :disabled="saving" @click="setting = null"><X :size="20"/></button></div>
        <div class="field-grid">
          <label class="field wide">学期名称 <input v-model="setting.term" maxlength="64" required placeholder="例如 2026 秋季"></label>
          <label class="field">开始日期 <input v-model="setting.startDate" type="date" required></label>
          <label class="field">结束日期 <input v-model="setting.endDate" type="date" required></label>
        </div>
        <p v-if="settingError" role="alert" class="danger-text">{{ settingError }}</p>
        <div class="toolbar modal-actions">
          <button type="button" class="button" :disabled="saving" @click="setting = null">取消</button>
          <button type="submit" class="button primary" :disabled="saving">保存学期</button>
        </div>
      </form>
    </div>
  </Teleport>
</template>

<style scoped>
.comment-tools { margin:12px 0; flex-wrap:wrap; }
.comment-evidence { padding:12px; border:1px solid #e2ece6; border-radius:8px; max-height:300px; overflow:auto; }
.comment-evidence div { margin-top:8px; }
.comment-evidence ul { padding-left:18px; margin:3px 0; overflow-wrap:anywhere; }
</style>
