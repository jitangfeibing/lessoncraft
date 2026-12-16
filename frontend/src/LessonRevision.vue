<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { X } from 'lucide-vue-next'
import { api } from './client'

const props = defineProps({ content: String, form: Object })
const emit = defineEmits(['close', 'adopt'])
const dialog = ref(null)
const selected = ref(0)
const instruction = ref('')
const proposal = ref('')
const busy = ref(false)
const errorMessage = ref('')

const original = props.content
const sourceStart = original.search(/^\*\*资料库来源\*\*$/m)
const bodyEnd = sourceStart < 0 ? original.length : sourceStart
const headings = [...original.slice(0, bodyEnd).matchAll(/^(#{1,6})[ \t]+([^\r\n]+)(?:\r?\n|$)/gm)]
const sections = headings.map((heading, index) => {
  const level = heading[1].length
  const parent = headings.slice(0, index).reverse().find(item => item[1].length < level)
  const next = headings.slice(index + 1).find(item => item[1].length <= level)
  const start = heading.index + heading[0].length
  const end = next?.index ?? bodyEnd
  return {level, start, end, heading:heading[2].trim(), parent:parent?.[2].trim()}
}).filter(section => section.level > 1 && original.slice(section.start, section.end).trim())
if (!sections.length) sections.push({start:0, end:bodyEnd, heading:'整篇教案'})

const section = computed(() => sections[selected.value])
const current = computed(() => original.slice(section.value.start, section.value.end).trim())
onMounted(() => dialog.value.showModal())
watch([selected, instruction], () => { proposal.value = '' })

async function generate() {
  busy.value = true
  errorMessage.value = ''
  try {
    const result = await api('/generate/lesson', {
      method:'POST',
      body:{...props.form, revision:{heading:section.value.heading, content:current.value, instruction:instruction.value.trim()}},
    })
    proposal.value = result.content
  } catch (error) {
    errorMessage.value = error.message
  } finally {
    busy.value = false
  }
}

function adopt() {
  const {start, end} = section.value
  const block = original.slice(start, end)
  // 原样保留章节前后的文本，确认时只替换所选正文。
  const leading = block.match(/^\s*/)[0]
  const trailing = block.match(/\s*$/)[0]
  emit('adopt', original.slice(0, start) + leading + proposal.value.trim() + trailing + original.slice(end))
  dialog.value.close()
}
</script>

<template>
  <dialog ref="dialog" class="modal lesson-revision" aria-labelledby="revision-title"
          @close="emit('close')" @cancel="busy && $event.preventDefault()">
    <div class="panel-heading">
      <h2 id="revision-title">按章节修订</h2>
      <button class="icon-btn" type="button" aria-label="关闭修订" :disabled="busy" @click="dialog.close()"><X :size="18"/></button>
    </div>
    <form @submit.prevent="generate">
      <div class="field-grid">
        <label class="field">
          <span>选择章节</span>
          <select v-model="selected" :disabled="busy">
            <option v-for="(item,index) in sections" :key="index" :value="index">{{ item.level > 2 && item.parent ? item.parent + ' · ' : '' }}{{ item.heading }}</option>
          </select>
        </label>
        <label class="field">
          <span>修改要求</span>
          <input v-model="instruction" maxlength="1000" placeholder="例如缩短探究活动，保留小组任务" :disabled="busy" required>
        </label>
        <label class="field"><span>当前章节</span><textarea :value="current" rows="8" readonly></textarea></label>
        <label v-if="proposal" class="field"><span>修订建议</span><textarea :value="proposal" rows="8" readonly></textarea></label>
      </div>
      <p v-if="errorMessage" class="danger-text" role="alert">{{ errorMessage }}</p>
      <div class="toolbar revision-actions">
        <button type="button" class="button" :disabled="busy" @click="dialog.close()">取消</button>
        <button type="submit" class="button" :disabled="busy || !instruction.trim()">{{ busy ? '生成中…' : '生成修订建议' }}</button>
        <button v-if="proposal" type="button" class="button primary" :disabled="busy" @click="adopt">采用修订</button>
      </div>
    </form>
  </dialog>
</template>

<style scoped>
.lesson-revision { width: min(calc(100% - 36px), 760px); margin: auto; border: 0; color: var(--ink); }
.lesson-revision::backdrop { background: #172a225e; }
.revision-actions { margin-top: 14px; }
</style>
