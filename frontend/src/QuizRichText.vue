<script setup>
import { computed } from 'vue'
import 'katex/dist/katex.min.css'
import { renderQuizText } from './quizMarkdown.js'

const props = defineProps({ text:String, urls:Map })
const html = computed(() => renderQuizText(props.text, props.urls))
</script>

<template>
  <div class="quiz-rich" v-html="html"/>
</template>

<style scoped>
.quiz-rich{min-width:0;overflow-wrap:anywhere;line-height:1.85}
.quiz-rich :deep(p + p){margin-top:.6em}
.quiz-rich :deep(table){border-collapse:collapse;margin:8px 0;min-width:50%;font-size:14px}
.quiz-rich :deep(th),.quiz-rich :deep(td){border:1px solid #ccd9cf;padding:5px 12px;text-align:center}
.quiz-rich :deep(th){background:var(--surface)}
.quiz-rich :deep(img){display:block;max-width:100%;max-height:360px;margin:8px auto;object-fit:contain}
.quiz-rich :deep(.katex){font-size:1.12em}
.quiz-rich :deep(.katex-display){margin:.5em 0;overflow-x:auto;overflow-y:hidden;padding:4px}
</style>
