<script setup>
defineProps({ drafts: Array, disabled: Boolean, label: {type:String, default:'打开草稿'} })
const emit = defineEmits(['open'])

function select(event, drafts) {
  const draft = drafts.find(item => item.id === event.target.value)
  if (draft) emit('open', draft)
  event.target.value = ''
}
</script>

<template>
  <select :aria-label="label" :disabled="disabled || !drafts.length" @change="select($event, drafts)">
    <option value="">{{ drafts.length ? label : '暂无可选项' }}</option>
    <option v-for="draft in drafts" :key="draft.id" :value="draft.id">
      {{ draft.title }} · {{ new Date(draft.updatedAt).toLocaleString('zh-CN') }}
    </option>
  </select>
</template>
