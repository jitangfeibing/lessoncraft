<script setup>
import { computed, ref } from 'vue'
import { Download, FileUp, X } from 'lucide-vue-next'
import { api, importTemplate, notify } from './client'

const props = defineProps({ kind:String, label:String })
const emit = defineEmits(['close','complete'])
const picker = ref(null)
const preview = ref(null)
const filename = ref('')
const busy = ref(false)
const error = ref('')
const rowIssues = computed(() => new Map(preview.value?.errors.map(row => [row.line,row.message])))
const skipped = computed(() => new Set(preview.value?.skipped))

async function run(action) {
  busy.value = true
  error.value = ''
  try { await action() }
  catch (failure) { error.value = failure.message }
  finally { busy.value = false }
}
function read(event) {
  const file = event.target.files[0]
  event.target.value = ''
  if (!file) return
  preview.value = null
  filename.value = file.name
  run(async () => {
    const body = new FormData()
    body.append('file', file)
    preview.value = await api(`/imports/${props.kind}/preview`,{method:'POST',body})
  })
}
function commit() {
  run(async () => {
    const result = await api(`/imports/${props.kind}/commit`,{method:'POST',body:preview.value.rows})
    notify(`已导入 ${result.imported} 条记录${result.skipped ? `，跳过 ${result.skipped} 条重复记录` : ''}`)
    emit('complete')
  })
}
</script>

<template>
  <div class="modal-backdrop" @click.self="!busy && emit('close')">
    <section class="modal import-modal" role="dialog" aria-modal="true" :aria-label="label + '批量导入'">
      <div class="panel-heading"><h2>{{ label }} · 批量导入</h2><button class="icon-btn" aria-label="关闭" :disabled="busy" @click="emit('close')"><X :size="20"/></button></div>
      <p class="muted">按模板填写 .xlsx 后上传。每批最多 500 条，确认后统一写入。</p>
      <p v-if="kind === 'students'" class="muted">按学号识别学生。资料一致的记录会跳过，资料冲突需修改后重新上传。</p>
      <p v-if="kind === 'grades'" class="muted">先配置对应年级的考试和科目。成绩列填写原始分或「缺考」。</p>
      <p v-if="kind === 'fitness'" class="muted">学期体测填写学期，毕业体测填写毕业年份。缺测时在测试状态列填写「缺测」，总分留空。</p>
      <div class="toolbar import-actions">
        <button class="button" :disabled="busy" @click="run(() => importTemplate(kind, label))"><Download :size="16"/> 下载模板</button>
        <input ref="picker" type="file" accept=".xlsx" hidden @change="read">
        <button class="button" :disabled="busy" @click="picker.click()"><FileUp :size="16"/> 选择 Excel</button>
        <span v-if="filename" class="muted">{{ filename }}</span>
      </div>
      <p v-if="error" class="danger-text import-status" role="alert">{{ error }}</p>
      <template v-if="preview">
        <p class="import-status">{{ preview.valid }} 条待新增，{{ skipped.size }} 条跳过，{{ rowIssues.size }} 条需修改。<span v-if="preview.rows.length > 20">下方预览前 20 条。</span></p>
        <ul v-if="preview.errors.length" class="import-errors danger-text">
          <li v-for="errorRow in preview.errors" :key="errorRow.line">第 {{ errorRow.line }} 行：{{ errorRow.message }}</li>
        </ul>
        <div class="table-scroll import-preview">
          <table><thead><tr><th>行号</th><th>校验结果</th><th v-for="header in preview.headers" :key="header">{{ header }}</th></tr></thead>
            <tbody><tr v-for="row in preview.rows.slice(0,20)" :key="row.line">
              <td>{{ row.line }}</td>
              <td><span :class="rowIssues.has(row.line) ? 'danger-text' : 'muted'">{{ rowIssues.has(row.line) ? '需修改' : skipped.has(row.line) ? '已存在' : '待新增' }}</span></td>
              <td v-for="key in preview.keys" :key="key">{{ row[key] || '—' }}</td>
            </tr></tbody>
          </table>
        </div>
      </template>
      <div class="toolbar modal-actions">
        <button class="button" :disabled="busy" @click="emit('close')">取消</button>
        <button class="button primary" :disabled="busy || !preview?.valid || !!preview?.errors.length" @click="commit">{{ busy ? '处理中…' : '确认导入' }}</button>
      </div>
    </section>
  </div>
</template>
