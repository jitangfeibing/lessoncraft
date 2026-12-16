<script setup>
import { computed, onMounted, ref } from 'vue'
import { X } from 'lucide-vue-next'
import { api, user } from './client'

const emit = defineEmits(['close', 'select', 'changed'])
const endpoint = '/knowledge/documents'
const dialog = ref(null)
const scope = ref('personal')
const documents = ref([])
const loading = ref(true)
const busy = ref(false)
const deleting = ref(null)
const replacing = ref(null)
const errorMessage = ref('')
const school = computed(() => scope.value === 'school')
const managesSchool = computed(() => school.value && user.value?.role === '管理员')
const canSearch = computed(() => documents.value.some(document => document.published !== false))
const scopedEndpoint = computed(() => endpoint + '?scope=' + scope.value)

onMounted(() => {
  dialog.value.showModal()
  load()
})

async function load() {
  loading.value = true
  errorMessage.value = ''
  try {
    documents.value = await api(scopedEndpoint.value)
  } catch (error) {
    errorMessage.value = error.message
  } finally {
    loading.value = false
  }
}

async function switchScope(next) {
  if (scope.value === next) return
  scope.value = next
  documents.value = []
  deleting.value = null
  replacing.value = null
  await load()
}

async function upload(event) {
  const form = event.currentTarget
  const body = new FormData(form)
  busy.value = true
  errorMessage.value = ''
  try {
    const path = replacing.value ? endpoint + '/' + replacing.value.id + '/replace' : scopedEndpoint.value
    const document = await api(path, { method: 'POST', body })
    if (replacing.value) {
      documents.value = documents.value.map(item => item.id === document.id ? document : item)
      emit('changed', document.id, document)
      replacing.value = null
    } else {
      documents.value.unshift(document)
    }
    form.reset()
  } catch (error) {
    errorMessage.value = error.message
  } finally {
    busy.value = false
  }
}

async function remove(id) {
  busy.value = true
  errorMessage.value = ''
  try {
    await api(`${endpoint}/${id}`, { method: 'DELETE' })
    documents.value = documents.value.filter(document => document.id !== id)
    deleting.value = null
    emit('changed', id)
  } catch (error) {
    errorMessage.value = error.message
  } finally {
    busy.value = false
  }
}

async function togglePublication(document) {
  busy.value = true
  errorMessage.value = ''
  try {
    const changed = await api(endpoint + '/' + document.id + '/publication', {
      method: 'PATCH', body: { published: !document.published },
    })
    documents.value = documents.value.map(item => item.id === changed.id ? changed : item)
    emit('changed', changed.id, changed)
  } catch (error) {
    errorMessage.value = error.message
  } finally {
    busy.value = false
  }
}

function select(document) {
  const selection = document ? {documentId:document.id, label:document.fileName} : {label:school.value ? '学校共享资料' : '全部资料'}
  if (school.value) selection.scope = scope.value
  emit('select', selection)
  dialog.value.close()
}
</script>

<template>
  <dialog ref="dialog" class="modal knowledge-dialog" aria-labelledby="knowledge-title" @close="emit('close')" @cancel="busy && $event.preventDefault()">
    <div class="panel-heading">
      <h2 id="knowledge-title">资料库</h2>
      <button class="icon-btn" type="button" aria-label="关闭我的资料" :disabled="busy" @click="dialog.close()"><X :size="18"/></button>
    </div>
    <div class="segmented knowledge-tabs" role="group" aria-label="资料范围">
      <button type="button" :class="{active: !school}" :aria-pressed="!school" :disabled="loading || busy" @click="switchScope('personal')">我的资料</button>
      <button type="button" :class="{active: school}" :aria-pressed="school" :disabled="loading || busy" @click="switchScope('school')">学校共享</button>
    </div>
    <form v-if="!school || managesSchool" :key="replacing?.id || scope" @submit.prevent="upload">
      <fieldset class="field-grid" :disabled="loading || busy">
        <p v-if="replacing" class="wide muted">正在替换 {{ replacing.fileName }}</p>
        <label class="field wide">资料文件<input name="file" type="file" required accept=".txt,.md,.csv,.docx,.pdf" aria-describedby="knowledge-types"></label>
        <p id="knowledge-types" class="muted wide">支持 TXT、MD、CSV、DOCX、文本 PDF，单份最多 10 MB。</p>
        <label class="field">发布机构（选填）<input name="publisher" maxlength="180" :value="replacing?.publisher"></label>
        <label class="field">版本（选填）<input name="version" maxlength="180" :value="replacing?.version"></label>
        <label class="field">学段（选填）<input name="stage" maxlength="180" :value="replacing?.stage"></label>
        <label class="field">学科（选填）<input name="subject" maxlength="180" :value="replacing?.subject"></label>
        <div class="wide toolbar">
          <button type="submit" class="button primary">{{ replacing ? '替换并发布' : school ? '上传并发布' : '上传资料' }}</button>
          <button v-if="replacing" type="button" class="button" @click="replacing = null">取消替换</button>
        </div>
      </fieldset>
    </form>
    <p v-if="errorMessage" class="danger-text knowledge-status" role="alert">{{ errorMessage }}</p>
    <p v-if="loading" class="muted knowledge-status" role="status">正在加载资料…</p>
    <template v-else-if="documents.length">
      <div class="knowledge-heading">
        <h3>{{ school ? '共享资料' : '已上传资料' }}</h3>
        <button v-if="canSearch" type="button" class="button small" :disabled="busy" @click="select(null)">查全部资料</button>
      </div>
      <ul class="knowledge-list">
        <li v-for="document in documents" :key="document.id" class="knowledge-row">
          <div class="knowledge-file">
            <strong>{{ document.fileName }}</strong>
            <small>{{ [document.published === false ? '已下架' : '', document.publisher, document.version, document.stage, document.subject].filter(Boolean).join(' · ') }}</small>
          </div>
          <div class="toolbar">
            <template v-if="deleting === document.id">
              <button type="button" class="button small danger" :disabled="busy" @click="remove(document.id)">确认删除</button>
              <button type="button" class="button small bare" :disabled="busy" @click="deleting = null">取消</button>
            </template>
            <template v-else>
              <button v-if="document.published !== false" type="button" class="button small" :disabled="busy" @click="select(document)">查这份</button>
              <template v-if="managesSchool">
                <button type="button" class="button small bare" :disabled="busy" @click="replacing = document">替换</button>
                <button type="button" class="button small bare" :disabled="busy" @click="togglePublication(document)">{{ document.published ? '下架' : '重新发布' }}</button>
              </template>
              <button v-else-if="!school" type="button" class="button small bare danger-text" :disabled="busy" @click="deleting = document.id">删除</button>
            </template>
          </div>
        </li>
      </ul>
    </template>
    <p v-else-if="!errorMessage" class="muted knowledge-status">{{ school ? '暂无学校共享资料。' : '还没有上传资料。' }}</p>
  </dialog>
</template>

<style scoped>
.knowledge-dialog { width: min(calc(100% - 36px), 600px); margin: auto; border: 0; color: var(--ink); }
.knowledge-dialog::backdrop { background: #172a225e; }
.knowledge-tabs { width: max-content; margin: 0 0 12px; }
.field-grid { margin: 0; padding: 0; border: 0; }
.wide { grid-column: 1 / -1; }
.knowledge-heading { display: flex; align-items: center; justify-content: space-between; gap: 10px; margin-top: 20px; }
.knowledge-heading h3 { font-size: 14px; }
.knowledge-list { padding: 0; list-style: none; }
.knowledge-row { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px; padding: 10px 0; border-top: 1px solid var(--line); }
.knowledge-file { flex: 1 1 180px; min-width: 0; font-size: 13px; overflow-wrap: anywhere; }
.knowledge-file small { display: block; margin-top: 4px; color: var(--muted); }
.knowledge-file small:empty { display: none; }
.knowledge-status { margin-top: 14px; }
</style>
