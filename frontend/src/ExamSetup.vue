<script setup>
import { ref } from 'vue'
import { Plus, X } from 'lucide-vue-next'
import { api, notify } from './client'

defineProps({ gradeGroups: Array })
const emit = defineEmits(['close', 'created'])
const exam = ref({ name:'', term:'', grade:'', subjects:[{ name:'', maxScore:'' }] })
const busy = ref(false)

async function save() {
  busy.value = true
  try {
    const result = await api('/records/exams',{method:'POST', body:exam.value})
    emit('created', result)
  } catch (error) {
    notify(error.message)
  } finally { busy.value = false }
}
</script>

<template>
  <div class="modal-backdrop" @click.self="!busy && emit('close')">
    <form class="modal" role="dialog" aria-modal="true" aria-label="新建考试" @submit.prevent="save">
      <div class="panel-heading"><h2>新建考试</h2><button type="button" class="icon-btn" aria-label="关闭" :disabled="busy" @click="emit('close')"><X :size="20"/></button></div>
      <div class="field-grid">
        <label class="field"><span>考试名称</span><input v-model.trim="exam.name" maxlength="160" required></label>
        <label class="field"><span>学期</span><input v-model.trim="exam.term" maxlength="80" placeholder="例如 2026 秋季" required></label>
        <label class="field"><span>年级</span><select v-model="exam.grade" required>
          <option value="" disabled>请选择年级</option>
          <optgroup v-for="group in gradeGroups" :key="group.label" :label="group.label">
            <option v-for="grade in group.grades" :key="grade">{{ grade }}</option>
          </optgroup>
        </select></label>
      </div>
      <fieldset class="panel exam-subjects">
        <legend>考试科目</legend>
        <div v-for="(subject, index) in exam.subjects" :key="index" class="exam-subject-row">
          <label class="field"><span>科目名称</span><input v-model.trim="subject.name" maxlength="80" required></label>
          <label class="field"><span>满分</span><input v-model="subject.maxScore" type="number" min="0.01" max="999.99" step="0.01" required></label>
          <button v-if="exam.subjects.length > 1" type="button" class="icon-btn" :aria-label="'移除科目 ' + (index + 1)" @click="exam.subjects.splice(index,1)"><X :size="16"/></button>
        </div>
        <button type="button" class="button small" :disabled="exam.subjects.length >= 20" @click="exam.subjects.push({name:'',maxScore:''})"><Plus :size="16"/> 添加科目</button>
      </fieldset>
      <div class="toolbar modal-actions">
        <button type="button" class="button" :disabled="busy" @click="emit('close')">取消</button>
        <button type="submit" class="button primary" :disabled="busy">{{ busy ? '保存中…' : '保存考试' }}</button>
      </div>
    </form>
  </div>
</template>

<style scoped>
.exam-subjects{margin:16px 0 0;padding:12px;min-width:0}
.exam-subjects legend{font-size:13px;font-weight:600;padding:0 5px}
.exam-subject-row{display:grid;grid-template-columns:minmax(0,2fr) minmax(0,1fr) auto;align-items:end;gap:8px;margin-bottom:10px}
</style>
