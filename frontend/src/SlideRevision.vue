<script setup>
import { onMounted, ref, watch } from 'vue'
import { X } from 'lucide-vue-next'
import { api } from './client'
import SlidePreview from './SlidePreview.vue'

const props = defineProps({ page:Object, template:String, title:String, grade:String, outline:String, previousTitle:String, nextTitle:String })
const emit = defineEmits(['close', 'adopt'])
const dialog = ref(null)
const instruction = ref('')
const proposal = ref(null)
const reason = ref('')
const busy = ref(false)
const previewReady = ref(false)
const errorMessage = ref('')
onMounted(() => dialog.value.showModal())
watch(instruction, () => { proposal.value = null })

async function generate() {
  busy.value = true
  proposal.value = null
  previewReady.value = false
  errorMessage.value = ''
  try {
    const result = await api('/generate/slides', {method:'POST', body:{title:props.title, grade:props.grade,
      outline:props.outline, template:props.template, revision:{slide:props.page, instruction:instruction.value.trim(),
        previousTitle:props.previousTitle || '', nextTitle:props.nextTitle || ''}}})
    proposal.value = result.slide
    reason.value = result.reason
  } catch (error) {
    errorMessage.value = error.message
  } finally {
    busy.value = false
  }
}

function adopt() {
  emit('adopt', proposal.value)
  dialog.value.close()
}
</script>

<template>
  <dialog ref="dialog" class="modal slide-revision" aria-labelledby="slide-revision-title"
          @close="emit('close')" @cancel="busy && $event.preventDefault()">
    <div class="panel-heading">
      <h2 id="slide-revision-title">单页 AI 优化</h2>
      <button type="button" class="icon-btn" aria-label="关闭修订" :disabled="busy" @click="dialog.close()"><X :size="18"/></button>
    </div>
    <form @submit.prevent="generate">
      <label class="field"><span>修改要求</span>
        <input v-model="instruction" maxlength="1000" :disabled="busy" required placeholder="例如把测量操作改成三步，保留记录表">
      </label>
      <div class="revision-pages" :class="{'has-proposal':proposal}">
        <section><h3>当前页</h3><SlidePreview :page="page" :template="template"/></section>
        <section v-if="proposal"><h3>修订建议</h3><SlidePreview :page="proposal" :template="template" @ready="previewReady = $event"/></section>
      </div>
      <p v-if="proposal && reason">{{ reason }}</p>
      <p v-if="errorMessage" class="danger-text" role="alert">{{ errorMessage }}</p>
      <div class="toolbar revision-actions">
        <button type="button" class="button" :disabled="busy" @click="dialog.close()">取消</button>
        <button type="submit" class="button" :disabled="busy || !instruction.trim()">{{ busy ? '生成中…' : '生成修订建议' }}</button>
        <button v-if="proposal" type="button" class="button primary" :disabled="busy || !previewReady" @click="adopt">采用修订</button>
      </div>
    </form>
  </dialog>
</template>

<style scoped>
.slide-revision { width:min(calc(100% - 32px), 1000px); margin:auto; border:0; color:var(--ink); }
.slide-revision::backdrop { background:#172a225e; }
.revision-pages { margin-top:10px; }
.revision-pages.has-proposal { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:12px; }
.revision-pages h3 { font-size:13px; margin:0 0 6px; }
.revision-actions { margin-top:14px; }
@media (max-width:640px) { .revision-pages.has-proposal { grid-template-columns:1fr; } }
</style>
