<script setup>
import { computed, ref } from 'vue'
import { X } from 'lucide-vue-next'
import { api, notify } from './client'

const props = defineProps({ type:String, initial:Object, students:Array, archive:String })
const emit = defineEmits(['close','saved'])
const form = ref({
  studentId:'', term:props.type === '学期' ? props.archive : '', graduationYear:props.type === '毕业' ? props.archive : '',
  measurementStatus:'已测', ...props.initial, type:props.type,
})
const graduation = computed(() => props.type === '毕业')
const busy = ref(false)
const error = ref('')
const metrics = [
  {key:'height', label:'身高（cm）', min:50, max:250, step:'0.01'},
  {key:'weight', label:'体重（kg）', min:10, max:250, step:'0.01'},
  {key:'vitalCapacity', label:'肺活量（mL）', min:100, max:15000, step:'1'},
]

async function save() {
  busy.value = true
  error.value = ''
  try {
    const path = '/records/fitness' + (props.initial?.id ? '/' + encodeURIComponent(props.initial.id) : '')
    const body = {...form.value, score:form.value.measurementStatus === '缺测' ? null : form.value.score}
    await api(path,{method:props.initial?.id ? 'PUT' : 'POST',body})
    emit('saved')
    notify('体测记录已保存')
  } catch (failure) { error.value = failure.message }
  finally { busy.value = false }
}
</script>

<template>
  <div class="modal-backdrop" @click.self="!busy && emit('close')">
    <form class="modal" role="dialog" aria-modal="true" aria-label="体测记录" @submit.prevent="save">
      <div class="panel-heading">
        <h2>{{ initial?.id ? '编辑' : '新增' }}{{ type }}体测</h2>
        <button class="icon-btn" type="button" aria-label="关闭" :disabled="busy" @click="emit('close')"><X :size="20"/></button>
      </div>
      <div class="field-grid">
        <label class="field wide">学生
          <select v-model="form.studentId" required>
            <option disabled value="">请选择学生</option>
            <option v-for="item in students" :key="item.id" :value="item.id">{{ item.name }} · {{ item.studentNo }} · {{ item.className }}</option>
          </select>
        </label>
        <label v-if="graduation" class="field">毕业年份 <input v-model="form.graduationYear" type="number" min="2000" max="2100" required></label>
        <label class="field">测试学期 <input v-model="form.term" :required="!graduation" placeholder="例如 2026 秋季"></label>
        <label class="field">测试状态
          <select v-model="form.measurementStatus"><option>已测</option><option>缺测</option></select>
        </label>
        <label v-if="form.measurementStatus === '已测'" class="field">录入总分
          <input v-model="form.score" type="number" min="0" max="100" step="0.01" required>
        </label>
        <label class="field">测试日期 <input v-model="form.measuredOn" type="date"></label>
        <label v-for="metric in metrics" :key="metric.key" class="field">{{ metric.label }}
          <input v-model="form[metric.key]" type="number" :min="metric.min" :max="metric.max" :step="metric.step">
        </label>
        <label class="field wide">评语 <textarea v-model="form.detail" maxlength="3000" rows="2"></textarea></label>
      </div>
      <p v-if="error" class="danger-text" role="alert">{{ error }}</p>
      <div class="toolbar modal-actions">
        <button type="button" class="button" :disabled="busy" @click="emit('close')">取消</button>
        <button type="submit" class="button primary" :disabled="busy">{{ busy ? '保存中…' : '保存' }}</button>
      </div>
    </form>
  </div>
</template>
