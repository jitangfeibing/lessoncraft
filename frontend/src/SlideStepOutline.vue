<script setup>
import { computed, ref } from 'vue'
import { BookOpen, ChevronDown, Code2, Palette, Presentation } from 'lucide-vue-next'
import SlideConversation from './SlideConversation.vue'
import SlideThemeGallery from './SlideThemeGallery.vue'
import { markdown } from './client'

const props = defineProps({
  title: String,
  grade: String,
  messages: Array,
  quickReplies: Array,
  templates: Array,
  suggestedTheme: String,
  sourceName: String,
  busy: String,
  hasDeck: Boolean,
  outlineChanged: Boolean,
  generating: Boolean,
})
const outline = defineModel('outline', { type: String, default: '' })
const theme = defineModel('theme', { type: String, default: '' })
const emit = defineEmits(['send', 'generate', 'returnDeck'])

const editing = ref(false)
const themesOpen = ref(false)
const current = computed(() => props.templates.find(item => item.id === theme.value))
const rendered = computed(() => markdown(outline.value))
const hasPages = computed(() => /^##[ \t]+\S/m.test(outline.value))
const cannotGenerate = computed(() => Boolean(props.busy) || props.generating || !hasPages.value || !current.value)
const swatches = (item) => [item?.colors?.accent, item?.colors?.accent2].filter(Boolean)
</script>

<template>
  <div class="outline-room">
    <SlideConversation
      title="课工坊小助手"
      :messages="messages" :suggestions="quickReplies"
      :pending="busy === 'outline' ? '正在整理课件大纲…' : ''"
      :disabled="Boolean(busy)" placeholder="继续调整大纲，例如增加一次随堂练习"
      @send="emit('send', $event)"
    >
      <template #empty>告诉我这节课要讲什么，我会帮你列出逐页大纲。</template>
    </SlideConversation>

    <section class="outline-main panel" aria-label="大纲画布">
      <div class="theme-strip">
        <button type="button" class="button theme-toggle" :aria-expanded="themesOpen" :disabled="Boolean(busy) || !templates.length"
                @click="themesOpen = !themesOpen">
          <Palette :size="16"/>
          <span>{{ current?.name || '课件主题' }}</span>
          <span v-if="current" class="swatches" aria-hidden="true">
            <i v-for="(hex, index) in swatches(current)" :key="index" :style="{ background: '#' + hex }"></i>
          </span>
          <small v-if="current && theme === suggestedTheme" class="recommended">推荐</small>
          <ChevronDown :size="15" :class="{ flipped: themesOpen }"/>
        </button>
        <div class="generate-actions">
          <template v-if="hasDeck && !outlineChanged">
            <button type="button" class="button" :disabled="cannotGenerate" @click="emit('generate')">重新生成 PPT</button>
            <button type="button" class="button primary generate" @click="emit('returnDeck')">
              <Presentation :size="17"/>返回当前课件
            </button>
          </template>
          <template v-else>
            <button v-if="hasDeck" type="button" class="button" @click="emit('returnDeck')">返回原课件</button>
            <button type="button" class="button primary generate" :disabled="cannotGenerate" @click="emit('generate')">
              <Presentation :size="17"/>{{ busy === 'generate' ? '正在提交…' : outlineChanged ? '按新大纲重新生成' : '生成 PPT' }}
            </button>
          </template>
        </div>
      </div>
      <p v-if="hasDeck && outlineChanged" class="outline-notice" role="status">大纲已修改。重新生成后，新课件将使用这版大纲。</p>

      <SlideThemeGallery v-if="themesOpen" v-model="theme" :templates="templates" :suggested-theme="suggestedTheme"
                         :disabled="Boolean(busy)" class="outline-themes"/>

      <section class="outline-document">
        <header class="document-bar">
          <div class="document-details">
            <h2>课件大纲</h2>
            <small v-if="grade || sourceName">{{ [grade, sourceName].filter(Boolean).join(' · ') }}</small>
          </div>
          <div class="view-controls" aria-label="大纲显示方式">
            <button type="button" :aria-pressed="!editing" @click="editing = false"><BookOpen :size="14"/>阅读预览</button>
            <button type="button" :aria-pressed="editing" @click="editing = true"><Code2 :size="15"/>编辑 Markdown</button>
          </div>
        </header>
        <div v-if="editing" class="markdown-editor">
          <textarea v-model="outline" :disabled="Boolean(busy)" maxlength="24000" spellcheck="false" aria-label="Markdown 大纲"
                    placeholder="# 课件标题" rows="12"></textarea>
          <small>用 # 标记课件标题，用 ## 标记每页标题。</small>
          <small v-if="outline.trim() && !hasPages" class="danger-text">请至少添加一个以 ## 开头的页标题。</small>
        </div>
        <article v-else-if="outline.trim()" class="markdown-sheet" v-html="rendered"></article>
        <div v-else class="outline-empty">
          <BookOpen :size="25" :stroke-width="1.5"/>
          <strong>{{ busy === 'outline' ? '正在整理大纲' : (title || '大纲画布') }}</strong>
          <small>{{ busy === 'outline' ? '逐页大纲将在这里显示。' : '在对话中描述课件，或切换到 Markdown 开始编辑。' }}</small>
        </div>
      </section>
    </section>
  </div>
</template>

<style scoped>
.outline-room { display: grid; grid-template-columns: minmax(255px, 360px) minmax(0, 1fr); gap: 14px; height: max(565px, calc(100dvh - 150px)); }
.outline-main { display: flex; flex-direction: column; min-height: 0; overflow: auto; box-shadow: none; scrollbar-width: thin; }
.theme-strip, .document-bar { display: flex; gap: 10px; justify-content: space-between; align-items: center; flex-wrap: wrap; }
.theme-strip { padding: 13px 16px; border-bottom: 1px solid var(--line); position: sticky; top: 0; z-index: 1; background: #fff; }
.theme-toggle span { white-space: normal; text-align: left; }
.generate { padding-inline: 16px; }
.generate-actions { display: flex; flex-wrap: wrap; gap: 8px; }
.outline-notice { margin: 0; padding: 9px 16px; background: #fff5df; color: #734a18; font-size: 13px; }
.flipped { transform: rotate(180deg); }
.swatches { display: inline-flex; align-items: center; gap: 4px; }
.swatches i { display: block; width: 13px; height: 13px; border: 1px solid #0002; border-radius: 50%; }
.recommended { color: var(--brand); background: var(--accent); }
.recommended { border-radius: 99px; padding: 2px 6px; font-size: 10px; }
.outline-themes { border-bottom: 1px solid var(--line); }
.outline-document { flex: 1; padding: 0 16px 16px; }
.document-bar { padding: 12px 0; border-bottom: 1px solid var(--line); }
.document-details { min-width: 0; display: flex; flex-wrap: wrap; align-items: baseline; gap: 4px 9px; }
.document-details h2 { font-size: 14px; }
.document-details small { color: var(--sub); font-size: 11px; overflow-wrap: anywhere; }
.view-controls { display: flex; gap: 3px; }
.view-controls button { display: inline-flex; align-items: center; gap: 5px; border: 0; background: transparent; padding: 5px 8px; border-radius: 6px; color: var(--sub); font-size: 12px; }
.view-controls button[aria-pressed="true"] { background: var(--accent); color: var(--brand); font-weight: 650; }
.markdown-sheet { max-width: 790px; margin: 0 auto; padding: 23px clamp(8px, 3vw, 24px) 34px; line-height: 1.75; overflow-wrap: anywhere; }
.markdown-sheet :deep(h1) { font-size: clamp(23px, 3vw, 33px); line-height: 1.3; letter-spacing: -.04em; color: #1b3b2d; }
.markdown-sheet :deep(h2) { margin: 24px 0 8px; padding-top: 14px; border-top: 1px solid var(--line); font-size: 18px; color: #244f3d; }
.markdown-sheet :deep(h3) { margin: 16px 0 5px; font-size: 15px; }
.markdown-sheet :deep(ul), .markdown-sheet :deep(ol) { padding-left: 22px; }
.markdown-sheet :deep(li), .markdown-sheet :deep(p) { font-size: 14px; }
.markdown-sheet :deep(blockquote) { margin: 10px 0; padding: 6px 12px; border-left: 3px solid #b8d6c4; color: var(--sub); background: #f6faf7; }
.markdown-sheet :deep(pre) { overflow: auto; }
.markdown-sheet :deep(img) { max-width: 100%; }
.markdown-editor { display: grid; gap: 7px; padding-top: 14px; }
.markdown-editor textarea { width: 100%; min-height: min(420px, 55vh); resize: vertical; border: 1px solid #dce7df; border-radius: 10px; padding: 14px; background: #fbfcfb; font-family: ui-monospace, Consolas, monospace; font-size: 14px; line-height: 1.65; }
.markdown-editor small, .outline-empty small { color: var(--sub); }
.markdown-editor .danger-text { color: #a03838; }
.outline-empty { min-height: 240px; display: grid; align-content: center; justify-items: center; gap: 9px; text-align: center; color: var(--brand); }
@media (max-width: 920px) {
  .outline-room { height: auto; grid-template-columns: 1fr; }
  .outline-room > aside { height: min(480px, 85dvh); }
  .outline-main { overflow: visible; }
}
</style>
