<script setup>
import { computed, ref } from 'vue'
import { X } from 'lucide-vue-next'
import { api, notify } from './client'
import { inTimetableWeek, lessonLabel, slotTime } from './timetable'

const props = defineProps({ slots: Array, initial: Object })
const emit = defineEmits(['close', 'submitted'])
const week = ref(props.initial.week || 1)
const slotId = ref('')
const targetId = ref('')
const detail = ref('')
const busy = ref(false)
const candidates = computed(() => props.slots.filter(row => inTimetableWeek(row, week.value)
  && (!props.initial.term || row.term === props.initial.term)
  && (!props.initial.className || row.className === props.initial.className))
  .sort((a, b) => a.term.localeCompare(b.term) || a.className.localeCompare(b.className) || a.day - b.day || a.period - b.period))
const first = computed(() => candidates.value.find(row => row.id === slotId.value))
const targets = computed(() => first.value ? candidates.value.filter(row => row.id !== slotId.value
  && row.term === first.value.term && row.className === first.value.className) : [])
const second = computed(() => targets.value.find(row => row.id === targetId.value))
const optionLabel = row => `${row.className} · ${row.term} · ${slotTime(row)} · ${lessonLabel(row)}`

async function submit() {
  if (!first.value || !second.value || !detail.value.trim()) return
  busy.value = true
  try {
    await api('/records/swaps', { method:'POST', body:{ week:week.value, slotId:slotId.value, targetId:targetId.value, detail:detail.value } })
    emit('submitted')
  } catch (error) { notify(error.message) }
  finally { busy.value = false }
}
</script>

<template>
  <div class="modal-backdrop" @click.self="!busy && emit('close')">
    <form class="modal" role="dialog" aria-modal="true" aria-label="申请单周换课" @submit.prevent="submit">
      <div class="panel-heading">
        <h2>申请单周换课</h2>
        <button type="button" class="icon-btn" aria-label="关闭" :disabled="busy" @click="emit('close')"><X :size="20"/></button>
      </div>
      <div class="field-grid">
        <label class="field wide">调整周次
          <select v-model.number="week" :disabled="busy" @change="slotId = ''; targetId = ''">
            <option v-for="n in 30" :key="n" :value="n">第 {{ n }} 周</option>
          </select>
        </label>
        <label class="field wide">原课次
          <select v-model="slotId" :disabled="busy" @change="targetId = ''">
            <option value="" disabled>{{ candidates.length ? '请选择原课次' : '此周暂无可选课次' }}</option>
            <option v-for="row in candidates" :key="row.id" :value="row.id">{{ optionLabel(row) }}</option>
          </select>
        </label>
        <label class="field wide">目标课次
          <select v-model="targetId" :disabled="busy || !targets.length">
            <option value="" disabled>{{ first && !targets.length ? '同班此周暂无其他可选课次' : '请选择目标课次' }}</option>
            <option v-for="row in targets" :key="row.id" :value="row.id">{{ optionLabel(row) }}</option>
          </select>
        </label>
        <div v-if="first && second" class="field wide">
          <strong>第 {{ week }} 周调整后</strong>
          <span>{{ slotTime(first) }} · {{ lessonLabel(second) }}</span>
          <span>{{ slotTime(second) }} · {{ lessonLabel(first) }}</span>
        </div>
        <label class="field wide">换课原因
          <textarea v-model="detail" rows="3" maxlength="3000" :disabled="busy" required></textarea>
        </label>
      </div>
      <div class="toolbar modal-actions">
        <button type="button" class="button" :disabled="busy" @click="emit('close')">取消</button>
        <button type="submit" class="button primary" :disabled="busy || !first || !second || !detail.trim()">提交申请</button>
      </div>
    </form>
  </div>
</template>
