<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { ArrowLeft, ArrowRight, Check, Download, FileUp, Pencil, Plus, Search, Trash2, X } from 'lucide-vue-next'
import FormField from './FormField.vue'
import ImportDesk from './ImportDesk.vue'
import ExamSetup from './ExamSetup.vue'
import ExamSummary from './ExamSummary.vue'
import AccountScopeFields from './AccountScopeFields.vue'
import SwapRequest from './SwapRequest.vue'
import StudentDetail from './StudentDetail.vue'
import { collections, weekday } from './catalog'
import { api, exportFile, notify, user } from './client'
import { inTimetableWeek, lessonLabel, periodLabel, slotTime } from './timetable'

const props = defineProps({kind:String,label:String,initialStatus:String})
const config = collections[props.kind]
const studentManagement = props.kind === 'students'
const approvals = ['swaps','corrections'].includes(props.kind)
const gradeManagement = props.kind === 'grades'
const correctionManagement = props.kind === 'corrections'
const remedialManagement = props.kind === 'remedial'
const accountManagement = props.kind === 'accounts'
const observations = ['awards','behavior'].includes(props.kind)
const studentGradeGroups = [
  {label:'初中', grades:['七年级', '八年级', '九年级']},
  {label:'高中', grades:['高一', '高二', '高三']},
]
const rows = ref([])
const refs = ref({})
const classDirectory = ref([])
const classDirectoryStatus = ref('idle')
const search = ref('')
const facet = ref(approvals && ['待审核','已通过','已驳回','已过期'].includes(props.initialStatus) ? props.initialStatus : '')
const remedialStatus = ref('')
const studentClass = ref('')
const studentStatus = ref(studentManagement && ['在读','转出','毕业'].includes(props.initialStatus) ? props.initialStatus : '')
const selectedStudent = ref('')
const observationGrade = ref('')
const observationClass = ref('')
const observationStudent = ref('')
const observationFrom = ref('')
const observationTo = ref('')
const page = ref(1)
const chosenClass = ref('六年级 1 班')
const chosenTerm = ref('2026 秋季')
const week = ref(1)
const scheduleView = ref('class')
const chosenTeacher = ref('')
const swapDraft = ref(null)
const schedulePeriods = [0,1,2,3,4,5,6,7,8]
const importing = ref(false)
const settingExam = ref(false)
const confirmingPublication = ref(false)
const examFilter = ref('')
const summarizing = ref(false)
const form = ref(null)
const editing = ref('')
const deleting = ref(null)
const busy = ref(false)
const loading = ref(true)
const admin = computed(() => user.value?.role === '管理员')
const homeroom = computed(() => user.value?.role === '班主任')
const assignments = computed(() => user.value?.teachingAssignments || [])
const canWrite = computed(() => {
  if (admin.value) return true
  if (['grades','corrections','remedial'].includes(props.kind)) return assignments.value.length > 0
  if (['timetable','swaps'].includes(props.kind)) return homeroom.value || assignments.value.length > 0
  return homeroom.value && ['students','awards','behavior'].includes(props.kind)
})
const schedule = props.kind === 'timetable'
const swapManagement = props.kind === 'swaps'
const canImport = ['students','grades','timetable'].includes(props.kind)
const extraColumns = {
  ...Object.fromEntries(['awards','behavior'].map(kind => [kind, [
    {key:'studentNo',label:'学号'}, {key:'recordedByName',label:'登记人'}, {key:'recordedAt',label:'登记时间'},
    {key:'editedByName',label:'最后修改人'}, {key:'editedAt',label:'最后修改时间'},
  ]])),
  grades:[{key:'maxScore',label:'满分'}],
  corrections:[{key:'applicantName',label:'申请人'}, {key:'submittedAt',label:'申请时间'},
    {key:'reviewerName',label:'审核人'}, {key:'reviewedAt',label:'审核时间'}],
  swaps:[{key:'swapPreview',label:'调整后课次'}, {key:'applicantName',label:'申请人'}, {key:'submittedAt',label:'申请时间'},
    {key:'reviewerName',label:'审核人'}, {key:'reviewedAt',label:'审核时间'}],
  remedial:[{key:'originalMark',label:'登记时原考'},{key:'maxScore',label:'科目满分'},{key:'outcome',label:'历史判定'}],
}
const columns = [...config.fields.filter(field => field.key !== 'password'), ...(extraColumns[props.kind] || []), ...(approvals ? [{key:'status',label:'审核状态'}] : [])]
const original = computed(() => rows.value.find(row => row.id === editing.value))
const matchingClasses = computed(() => classDirectoryStatus.value === 'ready'
  ? classDirectory.value.filter(row => row.grade === form.value?.grade && (admin.value || row.id === user.value?.homeroomClassId))
  : [])
const hasSelectedClass = computed(() => matchingClasses.value.some(row => row.className === form.value?.className))
const classPlaceholder = computed(() => {
  if (classDirectoryStatus.value === 'error') return '读取失败，请重新打开表单'
  if (!form.value?.grade) return '请先选择年级'
  if (classDirectoryStatus.value === 'loading') return '正在读取班级…'
  return matchingClasses.value.length ? '请选择班级' : '该年级暂无可选班级'
})
const remedialUsesSource = computed(() => remedialManagement && (!editing.value || Boolean(form.value?.originalGradeId)))
const formFields = computed(() => {
  const fields = config.fields
  if (!remedialManagement) return fields
  const inProgress = ['进行中','已完成'].includes(form.value?.status)
  const visibleFields = fields.filter(field => {
    if (remedialUsesSource.value && ['studentId','subject','term','exam'].includes(field.key)) return false
    if (field.key === 'score') return form.value?.status === '已完成'
    if (field.key === 'scheduledOn' && remedialUsesSource.value) return inProgress
    if (field.key === 'arrangement') return form.value?.type === '重修' && inProgress
    return true
  })
  return remedialUsesSource.value
    ? [{key:'originalGradeId',label:'原考成绩',type:'grades',options:[]}, ...visibleFields] : visibleFields
})
const optionKey = {students:'grade',grades:'subject',awards:'type',behavior:'type',remedial:'type',accounts:'status',swaps:'status',corrections:'status'}[props.kind]
const examRows = computed(() => gradeManagement && examFilter.value ? rows.value.filter(row => row.examId === examFilter.value) : rows.value)
const facets = computed(() => [...new Set([...examRows.value.map(row => row[optionKey]), facet.value].filter(Boolean))].sort())
const classes = computed(() => [...new Set([
  ...(user.value?.classNames || '').split('，'),
  ...[...rows.value, ...(refs.value.classes || [])].map(row => row.className),
].filter(Boolean))].sort())
const terms = computed(() => [...new Set([chosenTerm.value,...rows.value.map(row => row.term).filter(Boolean)])].sort())
const find = (key, id) => refs.value[key]?.find(row => row.id === id)
const selectedExam = computed(() => find('exams', examFilter.value))
const draftExams = computed(() => (refs.value.exams || []).filter(exam => !exam.publication))
const canEnterGrade = computed(() => !gradeManagement || (draftExams.value.length > 0 && !selectedExam.value?.publication))
const gradeToCorrect = computed(() => find('grades', form.value?.gradeId))
const teaches = (studentId, subject) => admin.value || assignments.value.some(item =>
  item.classId === find('students', studentId)?.classId && (!subject || item.subject === subject))
const inHomeroom = classId => admin.value || user.value?.homeroomClassId === classId
const currentExam = computed(() => find('exams', form.value?.examId))
const writableSubjects = computed(() => (currentExam.value?.subjects || []).filter(item =>
  form.value?.studentId && teaches(form.value.studentId, item.name)))
const currentSubject = computed(() => writableSubjects.value.find(item => item.id === form.value?.examSubjectId))
const examStudents = computed(() => (refs.value.students || []).filter(row =>
  (row.grade === currentExam.value?.grade || (form.value?.examId === original.value?.examId && row.id === original.value?.studentId))
  && currentExam.value?.subjects.some(item => teaches(row.id, item.name))))
const examLabel = exam => `${exam.term} · ${exam.grade} · ${exam.name}`
const getName = id => find('students', id)?.name || id
const observationGrades = computed(() => [...new Set((refs.value.students || []).map(row => row.grade))].sort())
const observationClasses = computed(() => [...new Set((refs.value.students || [])
  .filter(row => !observationGrade.value || row.grade === observationGrade.value).map(row => row.className))].sort())
const observationStudents = computed(() => (refs.value.students || []).filter(row =>
  (!observationGrade.value || row.grade === observationGrade.value) && (!observationClass.value || row.className === observationClass.value)))
const formatSlot = row => row ? `${row.className} · ${row.term} · ${slotTime(row)} · ${lessonLabel(row)}` : '课次已移除'
const gradeLabel = row => `${row.term} · ${row.exam} · ${getName(row.studentId)} · ${row.subject}`
const formatGrade = row => `${gradeLabel(row)} · ${row.absent ? '缺考' : row.score + ' 分'}`
const formatTime = value => new Date(value).toLocaleString('zh-CN', {hour12:false})
function value(row, key) {
  if (observations && key === 'studentNo') return find('students',row.studentId)?.studentNo || '—'
  if (accountManagement && key === 'classNames') {
    if (['管理员','校长','副校长'].includes(row.role)) return '全校'
    if (row.role === '级长') return row.managedGrade
    const classLabel = id => find('classes', id)?.className || id
    return [
      ...(row.homeroomClassId ? ['带班 ' + classLabel(row.homeroomClassId)] : []),
      ...(row.teachingAssignments || []).map(item => classLabel(item.classId) + ' · ' + item.subject),
      row.classNames,
    ].filter(Boolean).join('、') || '—'
  }
  if (key === 'studentId') return getName(row[key])
  if (key === 'gradeId') {
    const grade = find('grades', row[key])
    if (!grade) return '成绩已移除'
    const originalScore = Object.hasOwn(row, 'originalScore')
      ? (row.originalAbsent ? '缺考' : row.originalScore ?? '—') : '原分未留档'
    return `${gradeLabel(grade)} · ${originalScore}`
  }
  if (key === 'slotId') return formatSlot(row.slotBefore || find('timetable', row.slotId))
  if (key === 'targetId') return formatSlot(row.targetBefore || find('timetable', row.targetId))
  if (key === 'week' && swapManagement) return row.week ? `第 ${row.week} 周` : '未指定周次'
  if (key === 'swapPreview' && row.slotBefore && row.targetBefore) return [
    `${slotTime(row.slotBefore)} · ${lessonLabel(row.targetBefore)}`,
    `${slotTime(row.targetBefore)} · ${lessonLabel(row.slotBefore)}`,
  ].join('\n')
  if (key === 'day') return weekday(row[key])
  if (key === 'period') return periodLabel(row[key])
  if (key === 'score' && (gradeManagement || correctionManagement) && row.absent) return '缺考'
  if (key === 'originalMark') return row.originalAbsent ? '缺考' : row.originalScore ?? '—'
  if (['submittedAt','reviewedAt','recordedAt','editedAt'].includes(key) && row[key]) return formatTime(row[key])
  return row[key] ?? '—'
}
const studentClasses = computed(() => [...new Set(rows.value.filter(row => !facet.value || row.grade === facet.value).map(row => row.className))].filter(Boolean).sort())
const filtered = computed(() => examRows.value.filter(row => (!facet.value || row[optionKey] === facet.value)
  && (!studentClass.value || row.className === studentClass.value)
  && (!studentStatus.value || row.status === studentStatus.value)
  && (!observationGrade.value || find('students',row.studentId)?.grade === observationGrade.value)
  && (!observationClass.value || find('students',row.studentId)?.className === observationClass.value)
  && (!observationStudent.value || row.studentId === observationStudent.value)
  && (!observationFrom.value || row.date >= observationFrom.value)
  && (!observationTo.value || row.date <= observationTo.value)
  && (!remedialStatus.value || row.status === remedialStatus.value)
  && (!search.value.trim() || columns.some(col => String(value(row,col.key)).toLowerCase().includes(search.value.trim().toLowerCase())))))
const visible = computed(() => filtered.value.slice((page.value - 1) * 8, page.value * 8))
const pageCount = computed(() => Math.max(1, Math.ceil(filtered.value.length / 8)))
const termRows = computed(() => rows.value.filter(row => row.term === chosenTerm.value))
const teachers = computed(() => [...new Set(termRows.value.map(row => row.teacher).filter(Boolean))].sort((a,b) => a.localeCompare(b, 'zh-CN')))
const weeklyRows = computed(() => termRows.value.filter(row => inTimetableWeek(row, week.value)
  && (scheduleView.value === 'class' ? row.className === chosenClass.value : row.teacher === chosenTeacher.value)))
const scheduleCells = computed(() => Object.fromEntries(weeklyRows.value.map(row => [row.day + '-' + row.period,row])))
watch(teachers, names => { if (!names.includes(chosenTeacher.value)) chosenTeacher.value = names[0] || '' })
watch([search, facet, studentClass, studentStatus, remedialStatus, observationGrade, observationClass, observationStudent,
  observationFrom, observationTo], () => page.value = 1)
watch(observationClasses, names => { if (!names.includes(observationClass.value)) observationClass.value = '' })
watch(observationStudents, students => { if (!students.some(row => row.id === observationStudent.value)) observationStudent.value = '' })
watch(examFilter, () => { facet.value = ''; page.value = 1 })
watch(studentClasses, (options) => {
  if (studentClass.value && !options.includes(studentClass.value)) studentClass.value = ''
})
watch(pageCount, (count) => { if (page.value > count) page.value = count })

async function load() {
  try {
    const wanted = new Set(config.fields.map(field => field.type).filter(type => ['students','timetable','grades'].includes(type)))
    if (remedialManagement) wanted.add('grades')
    if (wanted.has('grades')) wanted.add('students')
    if (gradeManagement || correctionManagement) wanted.add('exams')
    if (accountManagement || schedule) wanted.add('classes')
    const result = await Promise.all([api('/records/' + props.kind), ...[...wanted].map(key => api('/records/' + key))])
    rows.value = result[0]
    refs.value = Object.fromEntries([...wanted].map((key,i) => [key, result[i + 1]]))
    if (schedule && classes.value.length && !classes.value.includes(chosenClass.value)) chosenClass.value = classes.value[0]
    if (schedule && rows.value.length && !rows.value.some(row => row.term === chosenTerm.value)) chosenTerm.value = rows.value[0].term
  } catch (error) { notify(error.message) }
  finally { loading.value = false }
}
onMounted(load)

async function loadClassDirectory() {
  if (classDirectoryStatus.value === 'loading') return
  classDirectoryStatus.value = 'loading'
  try {
    classDirectory.value = await api('/records/classes')
    classDirectoryStatus.value = 'ready'
  } catch (error) {
    classDirectoryStatus.value = 'error'
    notify(error.message)
  }
}

function options(field) {
  if (field.type === 'students') return (refs.value.students || [])
    .filter(row => props.kind === 'remedial' ? teaches(row.id) : inHomeroom(row.classId))
    .map(row => ({value:row.id,label:`${row.name} · ${row.studentNo} · ${row.className}`}))
  if (field.type === 'grades') {
    return (refs.value.grades || []).filter(row => {
      if (!teaches(row.studentId,row.subject)) return false
      if (remedialManagement) return row.examId && row.examSubjectId && !row.remedialId
      return !row.examId || find('exams',row.examId)?.publication
    }).map(row => ({value:row.id,label:formatGrade(row)}))
  }
  if (remedialManagement && field.key === 'status') {
    const statuses = {
      '待处理':['待处理','进行中','已取消'],
      '进行中':['进行中','已完成','已取消'],
    }
    return (statuses[original.value?.status] || ['待处理']).map(label => ({label,value:label}))
  }
  return field.options.map(item => ({value:item,label:field.key === 'day' ? weekday(item) : field.key === 'period' ? periodLabel(item) : item}))
}
function edit(row, day, period) {
  if (!canWrite.value || (row && !editable(row))) return
  editing.value = row?.id || ''
  const defaults = Object.fromEntries(config.fields.map(field => [field.key,field.options[0] ?? (field.type === 'date' ? new Date().toLocaleDateString('sv-SE') : '')]))
  form.value = row ? {...row} : { ...defaults, ...(schedule ? {className:chosenClass.value, term:chosenTerm.value,
    weekFrom:week.value, weekTo:20 < week.value ? week.value : 20, day:day || 1, period:period || 1} : {}) }
  if (observations && row) form.value.editedAt = row.editedAt || ''
  if (studentManagement && !row) {
    form.value.grade = ''
    loadClassDirectory()
  }
  if (gradeManagement) {
    if (!row) form.value.examId = examFilter.value
    form.value.absent = Boolean(row?.absent)
  }
  if (correctionManagement) form.value.absent = false
  if (remedialManagement && !row) form.value.originalGradeId = ''
  if (accountManagement) {
    form.value.teachingAssignments = (row?.teachingAssignments || []).map(item => ({...item}))
    form.value.homeroomClassId = row?.homeroomClassId || ''
    form.value.managedGrade = row?.managedGrade || ''
  }
}
function selectStudentGrade(grade) {
  form.value.grade = grade
  form.value.className = ''
}
function openSwap() {
  swapDraft.value = schedule ? {week:week.value, term:chosenTerm.value,
    className:scheduleView.value === 'class' ? chosenClass.value : ''} : {}
}
async function swapSubmitted() {
  swapDraft.value = null
  if (swapManagement) await load()
  notify('换课申请已提交')
}
function changeExam() {
  Object.assign(form.value, {studentId:'', examSubjectId:'', score:'', absent:false})
}
async function examCreated(exam) {
  settingExam.value = false
  await load()
  examFilter.value = exam.id
  notify('考试已创建')
}
function openSummary() {
  if (!examFilter.value) examFilter.value = refs.value.exams?.[0]?.id || ''
  summarizing.value = true
}
async function publishExam() {
  if (!selectedExam.value || busy.value) return
  busy.value = true
  try {
    await api('/records/exams/' + encodeURIComponent(selectedExam.value.id) + '/publish', {method:'POST'})
    confirmingPublication.value = false
    await load()
    notify('成绩已发布并锁定')
  } catch (error) { notify(error.message) }
  finally { busy.value = false }
}
async function save() {
  if (gradeManagement) {
    if (!currentExam.value || !form.value.studentId || !currentSubject.value
        || (!form.value.absent && String(form.value.score ?? '').trim() === '')) return notify('请填写成绩记录的必填项')
  } else if (correctionManagement) {
    if (!form.value.gradeId || !form.value.detail.trim() || (!form.value.absent && String(form.value.score ?? '').trim() === ''))
      return notify('请选择原成绩并填写更正结果和理由')
  } else if (remedialManagement && remedialUsesSource.value) {
    if (!form.value.originalGradeId || !form.value.detail.trim()) return notify('请选择原考成绩并填写原因')
    if (['进行中','已完成'].includes(form.value.status)) {
      if (!form.value.scheduledOn) return notify('请填写考试日期')
      if (form.value.type === '重修' && !form.value.arrangement?.trim()) return notify('请填写修读安排')
    }
    if (form.value.status === '已完成' && String(form.value.score ?? '').trim() === '') return notify('请填写结果成绩')
  } else if (config.fields.some(field => !field.optional && !String(form.value[field.key] ?? '').trim())) {
    return notify('请填写全部必填字段')
  }
  busy.value = true
  try {
    await api('/records/' + props.kind + (editing.value ? '/' + editing.value : ''), {method:editing.value ? 'PUT' : 'POST', body:form.value})
    form.value = null
    await load()
    notify(approvals ? '申请已提交' : '记录已保存')
  } catch (error) { notify(error.message) }
  finally { busy.value = false }
}
async function remove() {
  busy.value = true
  try {
    await api(`/records/${props.kind}/${deleting.value.id}`, {method:'DELETE'})
    deleting.value = null
    form.value = null
    await load()
    notify('记录已删除')
  } catch (error) { notify(error.message) }
  finally { busy.value = false }
}
async function review(row, decision) {
  busy.value = true
  try {
    const result = await api(`/records/${props.kind}/${row.id}/review`, {method:'POST',body:{decision}})
    await load()
    notify(result?.status === '已过期' ? result.reviewNote : '审核结果已保存')
  } catch (error) { notify(error.message) }
  finally { busy.value = false }
}
async function download() {
  busy.value = true
  try {
    const data = schedule ? weeklyRows.value : filtered.value
    await exportFile('xlsx',{title:props.label,headers:columns.map(col => col.label),rows:data.map(row => columns.map(col => value(row,col.key)))})
  } catch (error) { notify(error.message) }
  finally { busy.value = false }
}

function editable(row) {
  if (!canWrite.value) return false
  if (schedule && row.sourceSlotId) return false
  if (studentManagement && !studentGradeGroups.some(group => group.grades.includes(row.grade))) return false
  if (studentManagement && !inHomeroom(row.classId)) return false
  if (gradeManagement) {
    const exam = find('exams', row.examId)
    if (row.remedialId || !exam || exam.publication || !teaches(row.studentId, row.subject)) return false
  }
  if (['awards','behavior'].includes(props.kind) && !inHomeroom(find('students',row.studentId)?.classId)) return false
  if (props.kind === 'remedial' && !teaches(row.studentId,row.subject)) return false
  return !(props.kind === 'remedial' && ['已完成','已取消'].includes(row.status))
}

function removable(row) {
  if (props.kind === 'accounts') return !['admin', user.value?.id].includes(row.id)
  if (props.kind === 'remedial') return row.status === '待处理' && editable(row)
  if (schedule && row.excludedWeeks?.length) return false
  return editable(row)
}

async function imported() {
  importing.value = false
  await load()
}
</script>

<template>
  <section class="page-content">
    <div class="page-heading">
      <div><div class="eyebrow">教务管理</div><h1>{{ label }}</h1><p>{{ config.description }}</p></div>
      <div class="toolbar records-actions">
        <button v-if="gradeManagement && summarizing" class="button" @click="summarizing = false">成绩明细</button>
        <button v-if="gradeManagement && !summarizing" class="button" :disabled="loading" @click="openSummary">考试汇总</button>
        <button v-if="gradeManagement && admin && !summarizing" class="button" @click="settingExam = true">新建考试</button>
        <button v-if="gradeManagement && admin && selectedExam && !selectedExam.publication && !summarizing"
          class="button" :disabled="busy" @click="confirmingPublication = true">发布成绩</button>
        <button v-if="canImport && canWrite && canEnterGrade && !summarizing" class="button" :disabled="busy" @click="importing = true"><FileUp :size="17"/> 批量导入</button>
        <button v-if="!summarizing" class="button" :disabled="busy" @click="download"><Download :size="17"/> 导出 Excel</button>
        <button v-if="schedule && canWrite" class="button" :disabled="loading" @click="openSwap">申请本周换课</button>
        <button v-if="canWrite && canEnterGrade && !summarizing" class="button primary" :disabled="swapManagement && loading" @click="swapManagement ? openSwap() : edit()"><Plus :size="17"/> {{ approvals ? '提交申请' : schedule ? '添加课程' : gradeManagement ? '录入成绩' : '新增记录' }}</button>
      </div>
    </div>
    <div v-if="gradeManagement && selectedExam" class="toolbar exam-publication">
      <span class="pill">{{ selectedExam.publication ? '已发布' : '待发布' }}</span>
      <span v-if="selectedExam.publication" class="muted">
        {{ selectedExam.publication.publisherName }} · {{ formatTime(selectedExam.publication.publishedAt) }}
        <template v-if="canWrite"> · 可到<a href="#/corrections">成绩更正</a>提交申请</template>
      </span>
    </div>
    <ExamSummary v-if="summarizing" v-model:exam-id="examFilter" :exams="refs.exams"/>
    <div v-else-if="schedule" class="panel">
      <div class="table-toolbar schedule-filters">
        <label class="inline-field">查看方式 <select v-model="scheduleView"><option value="class">按班级</option><option value="teacher">按教师</option></select></label>
        <label v-if="scheduleView === 'class'" class="inline-field">班级 <select v-model="chosenClass"><option v-for="name in classes" :key="name">{{ name }}</option></select></label>
        <label v-else class="inline-field">教师 <select v-model="chosenTeacher"><option v-if="!teachers.length" value="">暂无教师</option><option v-for="teacher in teachers" :key="teacher">{{ teacher }}</option></select></label>
        <label class="inline-field">学期 <select v-model="chosenTerm"><option v-for="term in terms" :key="term">{{ term }}</option></select></label>
        <label class="inline-field">周次 <select v-model.number="week"><option v-for="n in 30" :key="n" :value="n">第 {{ n }} 周</option></select></label>
      </div>
      <div class="table-scroll"><table class="schedule"><thead><tr><th>节次</th><th v-for="day in 7" :key="day">{{ weekday(day) }}</th></tr></thead>
        <tbody><tr v-for="period in schedulePeriods" :key="period"><th>{{ periodLabel(period) }}</th><td v-for="day in 7" :key="day">
          <component v-if="scheduleCells[day+'-'+period]" :is="editable(scheduleCells[day+'-'+period]) ? 'button' : 'div'" class="schedule-card" :class="'tone-'+((period+day)%4)" @click="edit(scheduleCells[day+'-'+period])">
            <strong>{{ scheduleCells[day+'-'+period].subject }}</strong>
            <span>{{ scheduleView === 'teacher' ? scheduleCells[day+'-'+period].className : scheduleCells[day+'-'+period].teacher }}</span>
            <small>{{ scheduleCells[day+'-'+period].room }} · {{ scheduleCells[day+'-'+period].sourceSlotId ? '换课调整' : scheduleCells[day+'-'+period].parity }}</small>
          </component><button v-else-if="canWrite && scheduleView === 'class'" class="schedule-add" :aria-label="weekday(day) + periodLabel(period) + '添加课程'" @click="edit(null,day,period)"><Plus :size="16"/></button>
        </td></tr></tbody></table></div>
    </div>
    <div v-else class="panel">
      <div class="table-toolbar" :class="{'student-filters':kind === 'students'}"><label class="search"><Search :size="17"/><input v-model="search" placeholder="搜索记录" aria-label="搜索记录"></label>
        <select v-if="gradeManagement" v-model="examFilter" aria-label="筛选考试">
          <option value="">全部考试</option>
          <option v-for="exam in refs.exams" :key="exam.id" :value="exam.id">{{ examLabel(exam) }}</option>
        </select>
        <select v-if="optionKey" v-model="facet" aria-label="筛选记录"><option value="">全部{{ columns.find(col => col.key === optionKey)?.label }}</option><option v-for="item in facets" :key="item">{{ item }}</option></select>
        <select v-if="remedialManagement" v-model="remedialStatus" aria-label="筛选办理状态">
          <option value="">全部状态</option>
          <option v-for="status in ['待处理','进行中','已完成','已取消']" :key="status">{{ status }}</option>
        </select>
        <select v-if="kind === 'students'" v-model="studentClass" aria-label="筛选班级"><option value="">全部班级</option><option v-for="name in studentClasses" :key="name">{{ name }}</option></select>
        <select v-if="studentManagement" v-model="studentStatus" aria-label="筛选学籍状态">
          <option value="">全部学籍状态</option>
          <option v-for="status in ['在读','转出','毕业']" :key="status">{{ status }}</option>
        </select>
      </div>
      <div v-if="observations" class="table-toolbar records-actions">
        <select v-model="observationGrade" aria-label="筛选年级"><option value="">全部年级</option><option v-for="item in observationGrades" :key="item">{{ item }}</option></select>
        <select v-model="observationClass" aria-label="筛选班级"><option value="">全部班级</option><option v-for="item in observationClasses" :key="item">{{ item }}</option></select>
        <select v-model="observationStudent" aria-label="筛选学生"><option value="">全部学生</option><option v-for="item in observationStudents" :key="item.id" :value="item.id">{{ item.name }} · {{ item.studentNo }}</option></select>
        <label class="inline-field">开始日期 <input v-model="observationFrom" type="date" class="observation-date"></label>
        <label class="inline-field">结束日期 <input v-model="observationTo" type="date" class="observation-date" :min="observationFrom"></label>
      </div>
      <div class="table-scroll"><table><thead><tr><th v-for="column in columns" :key="column.key">{{ column.label }}</th><th>操作</th></tr></thead>
        <tbody><tr v-for="row in visible" :key="row.id">
          <td v-for="column in columns" :key="column.key"><span v-if="column.key === 'swapPreview'" style="white-space:pre-line">{{ value(row,column.key) }}</span>
            <span v-else :class="{pill:['status','type'].includes(column.key)}"
            :title="column.key === 'status' ? row.reviewNote : undefined">{{ value(row,column.key) }}</span></td>
          <td><div v-if="!approvals" class="row-actions"><button v-if="studentManagement" class="button small" @click="selectedStudent = row.id">详情</button><button v-if="editable(row)" class="icon-btn" title="编辑" aria-label="编辑" @click="edit(row)"><Pencil :size="16"/></button><button v-if="removable(row)" class="icon-btn danger-text" title="删除" aria-label="删除" @click="deleting = row"><Trash2 :size="16"/></button><span v-if="!editable(row)" class="muted">{{ gradeManagement && find('exams',row.examId)?.publication ? '已锁定' : studentManagement && row.grade === '六年级' ? '已归档' : '只读' }}</span></div>
            <div v-else-if="admin && row.status === '待审核'" class="row-actions"><button class="button small" :disabled="busy" @click="review(row,'已通过')"><Check :size="14"/> 通过</button><button class="button small danger-text" :disabled="busy" @click="review(row,'已驳回')">驳回</button></div>
            <span v-else class="muted">—</span>
          </td>
        </tr><tr v-if="!visible.length"><td :colspan="columns.length+1" class="empty-table">{{ loading ? '正在读取记录…' : '没有符合条件的记录' }}</td></tr></tbody>
      </table></div>
      <div class="pagination"><span>共 {{ filtered.length }} 条记录</span><div class="toolbar"><button class="icon-btn" aria-label="上一页" :disabled="page <= 1" @click="page--"><ArrowLeft :size="16"/></button><span>{{ page }} / {{ pageCount }}</span><button class="icon-btn" aria-label="下一页" :disabled="page >= pageCount" @click="page++"><ArrowRight :size="16"/></button></div></div>
    </div>
    <div v-if="form" class="modal-backdrop" @click.self="!busy && (form = null)">
      <form class="modal" role="dialog" aria-modal="true" aria-label="教务记录" @submit.prevent="save">
        <div class="panel-heading"><h2>{{ editing ? '编辑记录' : approvals ? '提交申请' : gradeManagement ? '录入成绩' : '新增记录' }}</h2><button type="button" class="icon-btn" aria-label="关闭" :disabled="busy" @click="form = null"><X :size="20"/></button></div>
        <div v-if="gradeManagement" class="field-grid">
          <label class="field"><span>考试</span><select v-model="form.examId" required :disabled="Boolean(editing)" @change="changeExam">
            <option value="" disabled>请选择待发布考试</option>
            <option v-for="exam in draftExams" :key="exam.id" :value="exam.id">{{ examLabel(exam) }}</option>
          </select></label>
          <label class="field"><span>学生</span><select v-model="form.studentId" required :disabled="Boolean(editing) || !examStudents.length" @change="form.examSubjectId = ''">
            <option value="" disabled>{{ currentExam && !examStudents.length ? '该考试暂无可选学生' : '请选择学生' }}</option>
            <option v-for="student in examStudents" :key="student.id" :value="student.id">{{ student.name }} · {{ student.studentNo }} · {{ student.className }}</option>
          </select></label>
          <label class="field"><span>科目</span><select v-model="form.examSubjectId" required :disabled="Boolean(editing) || !writableSubjects.length">
            <option value="" disabled>请选择科目</option>
            <option v-for="subject in writableSubjects" :key="subject.id" :value="subject.id">{{ subject.name }} · 满分 {{ subject.maxScore }}</option>
          </select></label>
          <label class="field"><span>考试情况</span><select v-model="form.absent" @change="form.score = ''">
            <option :value="false">已参加</option>
            <option :value="true">缺考</option>
          </select></label>
          <label v-if="!form.absent" class="field"><span>原始分</span>
            <input v-model="form.score" type="number" min="0" step="0.01" :max="currentSubject?.maxScore" :disabled="!currentSubject" required>
          </label>
        </div>
        <div v-else-if="correctionManagement" class="field-grid">
          <FormField v-model="form.gradeId" :field="config.fields[0]" :options="options(config.fields[0])" @update:model-value="form.absent = false; form.score = ''"/>
          <label v-if="gradeToCorrect?.examSubjectId" class="field"><span>更正为</span>
            <select v-model="form.absent" @change="form.score = ''"><option :value="false">实考分数</option><option :value="true">缺考</option></select>
          </label>
          <label v-if="!form.absent" class="field"><span>申请分数</span>
            <input v-model="form.score" type="number" min="0" :step="gradeToCorrect?.examSubjectId ? 0.01 : 1"
              :max="gradeToCorrect?.maxScore ?? 100" :disabled="!gradeToCorrect" required>
          </label>
          <FormField v-model="form.detail" :field="config.fields[2]"/>
        </div>
        <div v-else class="field-grid">
          <template v-for="field in formFields" :key="field.key">
            <label v-if="studentManagement && editing && ['grade','className'].includes(field.key)" class="field">
              <span>{{ field.label }}</span><input :value="form[field.key]" readonly>
            </label>
            <label v-else-if="studentManagement && field.key === 'grade'" class="field">
              <span>年级</span>
              <select :value="form.grade" @change="selectStudentGrade($event.target.value)">
                <option value="" disabled>请选择年级</option>
                <optgroup v-for="group in studentGradeGroups" :key="group.label" :label="group.label">
                  <option v-for="grade in group.grades" :key="grade" :value="grade">{{ grade }}</option>
                </optgroup>
              </select>
            </label>
            <label v-else-if="studentManagement && field.key === 'className'" class="field">
              <span>班级</span>
              <select :value="hasSelectedClass ? form.className : ''" :disabled="!matchingClasses.length" @change="form.className = $event.target.value">
                <option value="" disabled>{{ classPlaceholder }}</option>
                <option v-for="row in matchingClasses" :key="row.id" :value="row.className">{{ row.className }}</option>
              </select>
            </label>
            <AccountScopeFields v-else-if="accountManagement && field.key === 'classNames'"
              :role="form.role" :classes="refs.classes || []" :legacy-classes="form.classNames"
              v-model:assignments="form.teachingAssignments" v-model:homeroom="form.homeroomClassId" v-model:grade="form.managedGrade"/>
            <label v-else-if="remedialUsesSource && editing && field.key === 'originalGradeId'" class="field">
              <span>原考成绩</span><input :value="gradeLabel(form) + ' · ' + value(form,'originalMark')" readonly>
            </label>
            <label v-else-if="remedialUsesSource && editing && field.key === 'type'" class="field">
              <span>类型</span><input :value="form.type" readonly>
            </label>
            <label v-else-if="remedialManagement && field.key === 'score'" class="field">
              <span>结果成绩（满分 {{ form.maxScore ?? 100 }}）</span>
              <input v-model="form.score" type="number" min="0" :max="form.maxScore ?? 100" :step="remedialUsesSource ? 0.01 : 1" required>
            </label>
            <FormField v-else v-model="form[field.key]" :field="field" :options="options(field)"/>
          </template>
        </div>
        <div class="toolbar modal-actions">
          <button v-if="editing && schedule && removable(form)" type="button" class="button danger-text" :disabled="busy" @click="deleting = form">删除课次</button>
          <button type="button" class="button" :disabled="busy" @click="form = null">取消</button>
          <button type="submit" class="button primary" :disabled="busy || (studentManagement && !editing && !hasSelectedClass) || (gradeManagement && (!currentSubject || !form.studentId))">{{ busy ? '处理中…' : '保存' }}</button>
        </div>
      </form>
    </div>
    <div v-if="deleting" class="modal-backdrop" @click.self="!busy && (deleting = null)">
      <section class="modal compact" role="alertdialog" aria-modal="true" aria-label="删除教务记录"><h2>删除这条记录？</h2><p class="muted">请核对后确认。</p><div class="toolbar modal-actions"><button class="button" :disabled="busy" @click="deleting = null">取消</button><button class="button danger" :disabled="busy" @click="remove">确认删除</button></div></section>
    </div>
    <div v-if="confirmingPublication && selectedExam" class="modal-backdrop" @click.self="!busy && (confirmingPublication = false)">
      <section class="modal compact" role="alertdialog" aria-modal="true" aria-label="确认发布成绩">
        <h2>发布成绩</h2>
        <p>{{ examLabel(selectedExam) }}</p>
        <p class="muted">请核对缺考和未录入记录。发布会锁定本场考试的录入和导入，已有成绩可通过审批更正。</p>
        <div class="toolbar modal-actions">
          <button class="button" :disabled="busy" @click="confirmingPublication = false">取消</button>
          <button class="button primary" :disabled="busy" @click="publishExam">确认发布</button>
        </div>
      </section>
    </div>
    <ImportDesk v-if="importing" :kind="kind" :label="label" @close="importing = false" @complete="imported"/>
    <StudentDetail v-if="selectedStudent" :key="selectedStudent" :student-id="selectedStudent" @close="selectedStudent = ''" @updated="load"/>
    <SwapRequest v-if="swapDraft" :slots="schedule ? rows : refs.timetable || []" :initial="swapDraft" @close="swapDraft = null" @submitted="swapSubmitted"/>
    <ExamSetup v-if="settingExam" :grade-groups="studentGradeGroups" @close="settingExam = false" @created="examCreated"/>
  </section>
</template>

<style scoped>
.observation-date { background:#fbfdfb; border:1px solid #dfe8e1; border-radius:8px; padding:7px; color:var(--ink); }
</style>

<style scoped>
.exam-publication{margin-bottom:12px}
</style>
