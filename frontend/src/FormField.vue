<script setup>
defineProps({field:Object, modelValue:[String,Number], options:{type:Array,default:() => []}})
defineEmits(['update:modelValue'])
</script>
<template>
  <label class="field" :class="{wide: field.type === 'textarea'}">
    <span>{{ field.label }}</span>
    <textarea v-if="field.type === 'textarea'" :value="modelValue" rows="3" @input="$emit('update:modelValue', $event.target.value)"></textarea>
    <select v-else-if="['select','students','grades','timetable'].includes(field.type)" :value="modelValue ?? ''" @change="$emit('update:modelValue', $event.target.value)">
      <option value="" disabled>请选择</option>
      <option v-for="item in options" :key="item.value" :value="item.value">{{ item.label }}</option>
    </select>
    <input v-else :type="field.type === 'decimal' ? 'number' : field.type" :value="modelValue ?? ''" :min="['number','decimal'].includes(field.type) ? 0 : undefined" :step="field.type === 'decimal' ? '0.01' : undefined" :autocomplete="field.type === 'password' ? 'new-password' : undefined" @input="$emit('update:modelValue', $event.target.value)">
  </label>
</template>
