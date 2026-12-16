<script setup>
import { computed, onMounted, ref } from 'vue'
import { X } from 'lucide-vue-next'
import { api, notify, user } from './client'

const props = defineProps({ studentId: { type:String, required:true } })
const emit = defineEmits(['close','updated'])
const profile = ref(null)
const loading = ref(true)
const error = ref('')
const tab = ref('grades')
const transferOpen = ref(false)
const loadingClasses = ref(false)
const classes = ref([])
const targetClass = ref('')
const reason = ref('')
const saving = ref(false)
const transferError = ref('')
const tabs = {
  grades:{label:'成绩', columns:[['term','学期'],['exam','考试'],['subject','学科'],['score','成绩']]},
  fitness:{label:'体测', columns:[['term','学期'],['type','类型'],['graduationYear','毕业年份'],['score','总分'],['level','演示等级'],['measuredOn','测试日期']]},
  awards:{label:'奖惩', columns:[['date','日期'],['type','类型'],['level','级别'],['detail','事由'],['recordedByName','登记人']]},
  behavior:{label:'行为', columns:[['date','日期'],['type','类型'],['detail','描述'],['recordedByName','登记人']]},
  transfers:{label:'转班历史', columns:[['transferredAt','办理时间'],['fromClassName','原班级'],['toClassName','目标班级'],['reason','原因'],['operatorName','办理人']]},
}
const student = computed(() => profile.value?.student)
const canTransfer = computed(() => user.value?.role === '管理员' && student.value?.status === '在读' && student.value.grade !== '六年级')
const availableClasses = computed(() => classes.value.filter(row => row.grade === student.value?.grade && row.id !== student.value.classId))
const currentTab = computed(() => tabs[tab.value])

function cell(row, key) {
  if (tab.value === 'grades' && key === 'score' && row.absent) return '缺考'
  if (key === 'transferredAt') return new Date(row[key]).toLocaleString('zh-CN', { hour12:false })
  return row[key] ?? '—'
}

async function load() {
  error.value = ''
  try { profile.value = await api('/records/students/' + encodeURIComponent(props.studentId) + '/detail') }
  catch (failure) { profile.value = null; error.value = failure.message }
  finally { loading.value = false }
}
onMounted(load)

async function openTransfer() {
  transferOpen.value = true
  transferError.value = ''
  loadingClasses.value = true
  try { classes.value = await api('/records/classes') }
  catch (failure) { transferError.value = failure.message }
  finally { loadingClasses.value = false }
}

async function transfer() {
  if (saving.value || !targetClass.value || !reason.value.trim()) return
  saving.value = true
  transferError.value = ''
  try {
    await api('/records/students/' + encodeURIComponent(props.studentId) + '/transfer', {
      method:'POST',
      body:{ fromClassId:student.value.classId, toClassId:targetClass.value, reason:reason.value },
    })
    transferOpen.value = false
    targetClass.value = ''
    reason.value = ''
    tab.value = 'transfers'
    await load()
    emit('updated')
    notify('转班已办理')
  } catch (failure) { transferError.value = failure.message }
  finally { saving.value = false }
}
</script>

<template>
  <div class="modal-backdrop" @click.self="!saving && emit('close')">
    <section class="modal student-detail" role="dialog" aria-modal="true" aria-label="学生详情">
      <div class="panel-heading">
        <h2>学生详情</h2>
        <button class="icon-btn" aria-label="关闭" :disabled="saving" @click="emit('close')"><X :size="20"/></button>
      </div>
      <p v-if="loading" class="muted">正在读取学生档案…</p>
      <p v-else-if="error" role="alert">{{ error }}</p>
      <template v-else-if="student">
        <header class="student-detail-heading">
          <div><h3>{{ student.name }}</h3><p class="muted">{{ student.studentNo }} · {{ student.grade }} · {{ student.className }}</p></div>
          <span class="pill">{{ student.status }}</span>
        </header>
        <div class="toolbar student-detail-tabs" aria-label="学生相关记录">
          <button v-for="(section,key) in tabs" :key="key" class="button small" :class="{primary:tab === key}"
            :aria-pressed="tab === key" @click="tab = key">{{ section.label }}</button>
          <button v-if="canTransfer && !transferOpen" class="button small" @click="openTransfer">办理转班</button>
        </div>
        <form v-if="transferOpen" class="transfer-form" @submit.prevent="transfer">
          <div class="field-grid">
            <label class="field">原班级 <input :value="student.className" readonly></label>
            <label class="field">目标班级
              <select v-model="targetClass" :disabled="loadingClasses || saving" required>
                <option value="" disabled>{{ loadingClasses ? '正在读取班级…' : availableClasses.length ? '请选择目标班级' : '同年级暂无可选班级' }}</option>
                <option v-for="item in availableClasses" :key="item.id" :value="item.id">{{ item.className }}</option>
              </select>
            </label>
            <label class="field wide">转班原因 <textarea v-model="reason" maxlength="3000" rows="2" :disabled="saving" required></textarea></label>
          </div>
          <p v-if="transferError" role="alert">{{ transferError }}</p>
          <div class="toolbar modal-actions">
            <button type="button" class="button small" :disabled="saving" @click="transferOpen = false">取消转班</button>
            <button type="submit" class="button small primary" :disabled="saving || !targetClass || !reason.trim()">确认转班</button>
          </div>
        </form>
        <div class="table-scroll student-related">
          <table :aria-label="currentTab.label">
            <thead><tr><th v-for="[key,label] in currentTab.columns" :key="key">{{ label }}</th></tr></thead>
            <tbody>
              <tr v-for="row in profile[tab]" :key="row.id">
                <td v-for="[key] in currentTab.columns" :key="key">{{ cell(row,key) }}</td>
              </tr>
              <tr v-if="!profile[tab].length"><td :colspan="currentTab.columns.length" class="empty-table">暂无可查看的{{ currentTab.label }}记录</td></tr>
            </tbody>
          </table>
        </div>
      </template>
    </section>
  </div>
</template>

<style scoped>
.student-detail { width: min(100%, 880px); }
.student-detail-heading { display:flex; gap:12px; align-items:flex-start; justify-content:space-between; margin:16px 0; }
.student-detail-heading h3 { margin:0 0 4px; }
.student-detail-tabs { flex-wrap:wrap; margin:0 0 14px; }
.student-related { margin-top:14px; }
.transfer-form { padding:14px; border:1px solid #e2ece6; border-radius:8px; }
.transfer-form p { margin-top:10px; color:#96392f; }
</style>
