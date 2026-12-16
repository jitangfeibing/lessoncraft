<script setup>
import { computed, ref, watch } from 'vue'
import { ArrowLeft, ArrowRight, Download, Search } from 'lucide-vue-next'
import { api, exportFile, notify } from './client'

const props = defineProps({ exams:{type:Array, default:() => []} })
const examId = defineModel('examId', {type:String, required:true})
const summary = ref(null)
const state = ref('idle')
const error = ref('')
const search = ref('')
const className = ref('')
const page = ref(1)
const exporting = ref(false)
const pageSize = 20

watch(examId, async (id, previous, onCleanup) => {
  summary.value = null
  className.value = ''
  page.value = 1
  if (!id) { state.value = 'idle'; return }
  const request = new AbortController()
  onCleanup(() => request.abort())
  state.value = 'loading'
  try {
    const result = await api('/records/exams/' + encodeURIComponent(id) + '/summary', {signal:request.signal})
    if (request.signal.aborted) return
    summary.value = result
    state.value = 'ready'
  } catch (failure) {
    if (request.signal.aborted) return
    error.value = failure.message
    state.value = 'error'
  }
}, {immediate:true})

const classes = computed(() => [...new Set((summary.value?.rows || []).map(row => row.className))].sort())
const rows = computed(() => {
  const keyword = search.value.trim().toLowerCase()
  return (summary.value?.rows || []).filter(row => (!className.value || row.className === className.value)
    && (!keyword || row.name.toLowerCase().includes(keyword) || row.studentNo.toLowerCase().includes(keyword)))
})
const visible = computed(() => rows.value.slice((page.value - 1) * pageSize, page.value * pageSize))
const pageCount = computed(() => Math.max(1, Math.ceil(rows.value.length / pageSize)))
watch([search,className], () => page.value = 1)

function mark(row, subjectId) {
  const result = row.marks[subjectId]
  return result?.score ?? result?.state ?? '—'
}

async function download() {
  const result = summary.value
  if (!result || !rows.value.length) return
  const name = props.exams.find(item => item.id === examId.value)?.name || '考试'
  exporting.value = true
  try {
    await exportFile('xlsx', {
      title:name + '汇总',
      headers:['学号','姓名','班级', ...result.subjects.map(subject => subject.name), '总分','班级排名',
        ...(result.showGradeRank ? ['年级排名'] : [])],
      rows:rows.value.map(row => [row.studentNo,row.name,row.className,...result.subjects.map(subject => mark(row,subject.id)),
        row.total ?? '—',row.classRank ?? '—',...(result.showGradeRank ? [row.gradeRank ?? '—'] : [])]),
    })
  } catch (failure) { notify(failure.message) }
  finally { exporting.value = false }
}
</script>

<template>
  <div class="panel">
    <div class="table-toolbar student-filters">
      <select v-model="examId" aria-label="选择考试">
        <option value="">请选择考试</option>
        <option v-for="exam in exams" :key="exam.id" :value="exam.id">{{ exam.term }} · {{ exam.grade }} · {{ exam.name }}</option>
      </select>
      <select v-model="className" aria-label="筛选班级" :disabled="!classes.length">
        <option value="">全部班级</option>
        <option v-for="name in classes" :key="name">{{ name }}</option>
      </select>
      <label class="search"><Search :size="17"/><input v-model="search" placeholder="搜索姓名或学号" aria-label="搜索姓名或学号"></label>
      <button class="button" :disabled="exporting || !rows.length" @click="download"><Download :size="17"/> 导出 Excel</button>
    </div>
    <div v-if="summary" class="table-scroll">
      <table>
        <caption class="summary-caption muted">全科齐分才计算总分和排名。同分并列，名次按本次考试计算。</caption>
        <thead><tr>
          <th>学号</th><th>姓名</th><th>班级</th>
          <th v-for="subject in summary.subjects" :key="subject.id">{{ subject.name }}</th>
          <th>总分</th><th>班级排名</th><th v-if="summary.showGradeRank">年级排名</th>
        </tr></thead>
        <tbody>
          <tr v-for="row in visible" :key="row.studentId">
            <td>{{ row.studentNo }}</td><td>{{ row.name }}</td><td>{{ row.className }}</td>
            <td v-for="subject in summary.subjects" :key="subject.id">{{ mark(row,subject.id) }}</td>
            <td>{{ row.total ?? '—' }}</td><td>{{ row.classRank ?? '—' }}</td><td v-if="summary.showGradeRank">{{ row.gradeRank ?? '—' }}</td>
          </tr>
          <tr v-if="!visible.length"><td :colspan="summary.subjects.length + (summary.showGradeRank ? 6 : 5)" class="empty-table">没有符合条件的考试成绩</td></tr>
        </tbody>
      </table>
    </div>
    <div v-else class="empty-table" :role="state === 'error' ? 'alert' : 'status'">
      {{ state === 'loading' ? '正在读取考试汇总…' : state === 'error' ? error : '请选择要汇总的考试' }}
    </div>
    <div v-if="summary" class="pagination">
      <span>共 {{ rows.length }} 人</span>
      <div class="toolbar">
        <button class="icon-btn" aria-label="上一页" :disabled="page <= 1" @click="page--"><ArrowLeft :size="16"/></button>
        <span>{{ page }} / {{ pageCount }}</span>
        <button class="icon-btn" aria-label="下一页" :disabled="page >= pageCount" @click="page++"><ArrowRight :size="16"/></button>
      </div>
    </div>
  </div>
</template>

<style scoped>
.summary-caption{text-align:left;padding:10px 14px;font-size:13px}
</style>
