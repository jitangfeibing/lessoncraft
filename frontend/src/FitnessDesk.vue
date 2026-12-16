<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { Download, FileUp, Pencil, Plus, Search, Trash2 } from 'lucide-vue-next'
import { api, exportFile, notify, user } from './client'
import FitnessForm from './FitnessForm.vue'
import ImportDesk from './ImportDesk.vue'

const type = ref('学期')
const view = ref('table')
const archive = ref('')
const grade = ref('')
const classroom = ref('')
const gender = ref('')
const result = ref('')
const search = ref('')
const page = ref(1)
const students = ref([])
const rows = ref([])
const editor = ref(null)
const deleting = ref(null)
const importing = ref(false)
const busy = ref(false)
const loading = ref(true)
const index = computed(() => new Map(students.value.map(student => [student.id,student])))
const admin = computed(() => user.value?.role === '管理员')
const writableStudents = computed(() => students.value.filter(student => admin.value
  || (user.value?.role === '班主任' && student.classId === user.value.homeroomClassId)))
const writableIds = computed(() => new Set(writableStudents.value.map(student => student.id)))
const graduation = computed(() => type.value === '毕业')
const archiveKey = computed(() => graduation.value ? 'graduationYear' : 'term')
const records = computed(() => rows.value.filter(row => row.type === type.value).map(row => ({
  ...row, student:index.value.get(row.studentId) || {},
})))
const values = items => [...new Set(items.filter(item => item !== undefined && item !== null && item !== ''))].sort()
const archives = computed(() => values(records.value.map(row => String(row[archiveKey.value] ?? ''))).reverse())
const grades = computed(() => values(records.value.map(row => row.student.grade)))
const classes = computed(() => values(records.value.filter(row => !grade.value || row.student.grade === grade.value)
  .map(row => row.student.className)))
const missing = row => row.measurementStatus === '缺测'
const outcome = row => missing(row) ? '缺测' : row.level === '未达标' ? '未达标' : '达标'
const matching = computed(() => {
  const query = search.value.trim().toLowerCase()
  return records.value.filter(row => (!archive.value || String(row[archiveKey.value]) === archive.value)
    && (!grade.value || row.student.grade === grade.value) && (!classroom.value || row.student.className === classroom.value)
    && (!gender.value || row.student.gender === gender.value) && (!result.value || outcome(row) === result.value)
    && (!query || [row.student.name,row.student.studentNo].some(value => value?.toLowerCase().includes(query))))
})
const counts = computed(() => {
  const total = {'达标':0,'未达标':0,'缺测':0}
  for (const row of matching.value) total[outcome(row)]++
  return total
})
const pages = computed(() => Math.max(1,Math.ceil(matching.value.length / 8)))
const visible = computed(() => matching.value.slice((page.value - 1) * 8, page.value * 8))
const fields = computed(() => [
  ['studentNo','学号'], ['name','姓名'], ['grade','年级'], ['className','班级'], ['gender','性别'],
  ...(graduation.value ? [['graduationYear','毕业年份']] : []),
  ['term','测试学期'], ['measuredOn','测试日期'], ['measurementStatus','测试状态'], ['score','总分'], ['level','演示等级'],
  ['height','身高（cm）'], ['weight','体重（kg）'], ['vitalCapacity','肺活量（mL）'], ['bmi','BMI'], ['detail','评语'],
])
const cardFields = computed(() => fields.value.filter(([key]) => !['name','level'].includes(key)))

function value(row,key) {
  if (key === 'measurementStatus') return row.measurementStatus || '已测'
  return row.student[key] ?? row[key] ?? ''
}

function switchType(next) {
  type.value = next
  archive.value = ''
  grade.value = ''
  classroom.value = ''
  result.value = ''
  page.value = 1
}
watch([archive,grade,classroom,gender,result,search], () => page.value = 1)
watch(pages, count => { page.value = Math.min(page.value,count) })
watch(classes, options => { if (!options.includes(classroom.value)) classroom.value = '' })
watch(archives, options => { if (!options.includes(archive.value)) archive.value = '' })
watch(grades, options => { if (!options.includes(grade.value)) grade.value = '' })

async function load() {
  try { [rows.value, students.value] = await Promise.all([api('/records/fitness'),api('/records/students')]) }
  catch (failure) { notify(failure.message) }
  finally { loading.value = false }
}
onMounted(load)

async function remove() {
  busy.value = true
  try {
    await api('/records/fitness/' + encodeURIComponent(deleting.value.id), {method:'DELETE'})
    deleting.value = null
    await load()
    notify('体测记录已删除')
  } catch (failure) { notify(failure.message) }
  finally { busy.value = false }
}
async function download() {
  busy.value = true
  try {
    await exportFile('xlsx',{title:type.value+'体测',headers:fields.value.map(([, label])=>label),
      rows:matching.value.map(row=>fields.value.map(([key])=>value(row,key)))})
  } catch (failure) { notify(failure.message) }
  finally { busy.value = false }
}
</script>

<template>
  <section class="page-content">
    <div class="page-heading">
      <div><h1>体测成绩</h1><p>总分录入后显示演示等级。标记缺测时，总分留空。</p></div>
      <div class="toolbar records-actions">
        <button v-if="writableStudents.length" class="button" @click="importing = true"><FileUp :size="17"/> 批量导入</button>
        <button class="button" :disabled="busy || !matching.length" @click="download"><Download :size="17"/> 导出 Excel</button>
        <button v-if="writableStudents.length" class="button primary" @click="editor = {}"><Plus :size="17"/> 新增体测</button>
      </div>
    </div>
    <div class="toolbar fitness-tabs" aria-label="体测档案">
      <button v-for="label in ['学期','毕业']" :key="label" class="button" :class="{primary:type === label}" :aria-pressed="type === label" @click="switchType(label)">{{ label }}体测</button>
    </div>
    <div class="panel">
      <div class="table-toolbar records-actions">
        <label class="search"><Search :size="17"/><input v-model="search" placeholder="搜索姓名或学号" aria-label="搜索姓名或学号"></label>
        <select v-model="archive" :aria-label="graduation ? '筛选毕业年份' : '筛选学期'">
          <option value="">{{ graduation ? '全部毕业年份' : '全部学期' }}</option>
          <option v-for="item in archives" :key="item">{{ item }}</option>
        </select>
        <select v-model="grade" aria-label="筛选年级"><option value="">全部年级</option><option v-for="item in grades" :key="item">{{ item }}</option></select>
        <select v-model="classroom" aria-label="筛选班级"><option value="">全部班级</option><option v-for="item in classes" :key="item">{{ item }}</option></select>
        <select v-model="gender" aria-label="筛选性别">
          <option value="">全部性别</option><option v-for="item in ['男','女','未填写']" :key="item">{{ item }}</option>
        </select>
        <select v-model="result" aria-label="筛选达标状态">
          <option value="">全部达标状态</option><option v-for="item in ['达标','未达标','缺测']" :key="item">{{ item }}</option>
        </select>
        <select v-model="view" aria-label="显示方式"><option value="table">表格</option><option value="cards">卡片</option></select>
      </div>
      <div v-if="view === 'table'" class="table-scroll">
        <table aria-label="体测成绩">
          <thead><tr><th v-for="[key,label] in fields" :key="key">{{ label }}</th><th v-if="writableStudents.length">操作</th></tr></thead>
          <tbody>
            <tr v-for="row in visible" :key="row.id">
              <td v-for="[key] in fields" :key="key">{{ value(row,key) === '' ? '—' : value(row,key) }}</td>
              <td v-if="writableStudents.length">
                <div v-if="writableIds.has(row.studentId)" class="row-actions">
                  <button class="icon-btn" aria-label="编辑" @click="editor = row"><Pencil :size="16"/></button>
                  <button class="icon-btn danger-text" aria-label="删除" @click="deleting = row"><Trash2 :size="16"/></button>
                </div>
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <div v-else class="fitness-cards">
        <article v-for="row in visible" :key="row.id" class="fitness-card">
          <div class="panel-heading"><h2>{{ value(row,'name') }}</h2><span class="pill">{{ row.level }}</span></div>
          <dl><div v-for="[key,label] in cardFields" :key="key"><dt>{{ label }}</dt><dd>{{ value(row,key) === '' ? '—' : value(row,key) }}</dd></div></dl>
          <div v-if="writableIds.has(row.studentId)" class="toolbar">
            <button class="button small" @click="editor = row">编辑</button>
            <button class="button small danger-text" @click="deleting = row">删除</button>
          </div>
        </article>
      </div>
      <p v-if="!visible.length" class="empty-table">{{ loading ? '正在读取体测记录…' : '没有符合条件的记录' }}</p>
      <div class="pagination">
        <span>共 {{ matching.length }} 条 · 达标 {{ counts['达标'] }} · 未达标 {{ counts['未达标'] }} · 缺测 {{ counts['缺测'] }}</span>
        <div class="toolbar"><button class="button small" :disabled="page <= 1" @click="page--">上一页</button><span>{{ page }} / {{ pages }}</span><button class="button small" :disabled="page >= pages" @click="page++">下一页</button></div>
      </div>
    </div>
    <FitnessForm v-if="editor" :type="type" :initial="editor" :students="writableStudents" :archive="archive" @close="editor = null" @saved="editor = null; load()"/>
    <ImportDesk v-if="importing" kind="fitness" label="体测成绩" @close="importing = false" @complete="importing = false; load()"/>
    <div v-if="deleting" class="modal-backdrop" @click.self="!busy && (deleting = null)">
      <section class="modal compact" role="alertdialog" aria-modal="true" aria-label="删除体测记录">
        <h2>删除这条体测记录？</h2><p class="muted">{{ value(deleting,'name') }} · {{ deleting.type }}体测</p>
        <div class="toolbar modal-actions"><button class="button" :disabled="busy" @click="deleting = null">取消</button><button class="button danger" :disabled="busy" @click="remove">确认删除</button></div>
      </section>
    </div>
  </section>
</template>

<style scoped>
.fitness-tabs { margin-bottom: 14px; }
.fitness-cards { padding: 8px 16px 16px; display:grid; grid-template-columns:repeat(auto-fit,minmax(min(100%,240px),1fr)); gap:12px; }
.fitness-card { border:1px solid #e2ece6; border-radius:10px; padding:12px; }
.fitness-card dl { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px; margin:10px 0; }
.fitness-card dt { font-size:12px; color:var(--muted); }
.fitness-card dd { margin:3px 0 0; overflow-wrap:anywhere; }
</style>
