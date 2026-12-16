<script setup>
import { computed, nextTick, ref, shallowRef, watch, watchEffect } from 'vue'
import { api, notify } from './client'
import { safePreviewSvg, updateSlideText } from './slideSvg'

const props = defineProps({
  page: Object,
  title: String,
  grade: String,
  template: String,
  coverAsset: { type: String, default: '' },
  compact: { type: Boolean, default: false },
  editable: Boolean,
  disabled: Boolean,
})
const emit = defineEmits(['ready', 'update', 'busy'])
const image = ref('')
const problem = ref('')
const sourceSvg = computed(() => props.page?.svg?.trim() || '')
const inline = computed(() => props.editable && !props.compact && Boolean(sourceSvg.value))
const preview = shallowRef(null)
const canvas = ref(null)
const editor = ref(null)
const input = ref(null)
const saving = ref(false)
const editingDisabled = computed(() => props.disabled || saving.value)
const asImage = svg => 'data:image/svg+xml,' + encodeURIComponent(svg)

watch(
  () => [inline.value, sourceSvg.value || [props.page, props.title, props.grade, props.template, props.page ? '' : props.coverAsset]],
  ([editableSvg, source], _, onCleanup) => {
    problem.value = ''
    image.value = ''
    preview.value = null
    editor.value = null
    emit('ready', false)
    const svg = typeof source === 'string' ? source : ''
    // 配图 SVG 的 ASSET 引用由预览服务转换为可显示的数据地址。
    if (svg && !editableSvg && !/<(?:[\w.-]+:)?image\b/i.test(svg)) {
      image.value = asImage(svg)
      return
    }
    const request = new AbortController()
    const pending = setTimeout(async () => {
      try {
        const body = svg
          ? { page: { title: props.page.title, svg } }
          : { page: source[0] ?? null, title: source[1] || '', grade: source[2] || '',
              template: source[3] || '', coverAsset: source[4] || '' }
        const result = await api('/slides/preview', { method: 'POST', signal: request.signal, body })
        if (request.signal.aborted) return
        if (editableSvg) preview.value = safePreviewSvg(result.svg)
        else image.value = asImage(result.svg)
      } catch (error) {
        if (!request.signal.aborted) problem.value = error.message
      }
    }, props.compact ? 40 : 90)
    onCleanup(() => {
      clearTimeout(pending)
      request.abort()
    })
  },
  { immediate: true, deep: true },
)

watchEffect(() => {
  if (!canvas.value || !preview.value) return
  canvas.value.replaceChildren(preview.value)
  emit('ready', true)
}, { flush: 'post' })

watch([preview, editingDisabled], ([svg, disabled]) => {
  for (const node of svg?.querySelectorAll('[data-text-id]') || []) {
    node.setAttribute('tabindex', disabled ? '-1' : '0')
  }
}, { flush: 'post' })

function editorPosition(target) {
  const bounds = target.getBoundingClientRect()
  const frame = canvas.value.getBoundingClientRect()
  const style = getComputedStyle(target)
  const scale = target.getScreenCTM()?.a || frame.width / 1280
  const fontSize = Math.max(10, parseFloat(style.fontSize) * scale)
  const width = Math.min(frame.width, Math.max(64, bounds.width + 12))
  const height = Math.min(frame.height, Math.max(bounds.height + 6, fontSize + 8))
  const align = { start: 'left', middle: 'center', end: 'right' }[style.textAnchor] || 'left'
  const x = bounds.left - frame.left - (width - bounds.width) * { left: 0, center: 0.5, right: 1 }[align]
  const y = bounds.top - frame.top + (bounds.height - height) / 2
  return {
    left: Math.max(0, Math.min(x, frame.width - width)) + 'px',
    top: Math.max(0, Math.min(y, frame.height - height)) + 'px',
    width: width + 'px', height: height + 'px',
    fontSize: fontSize + 'px', fontFamily: style.fontFamily, fontWeight: style.fontWeight, textAlign: align,
  }
}

async function beginEdit(event) {
  if (editingDisabled.value || editor.value) return
  const target = event.target.closest?.('[data-text-id]')
  if (!target || !canvas.value.contains(target)) return
  event.preventDefault()
  editor.value = { target, id: target.dataset.textId, value: target.textContent, style: editorPosition(target) }
  await nextTick()
  input.value?.focus()
  input.value?.select()
}

watch(canvas, (element, _, onCleanup) => {
  if (!element) return
  const observer = new ResizeObserver(() => {
    if (editor.value) editor.value.style = editorPosition(editor.value.target)
  })
  observer.observe(element)
  onCleanup(() => observer.disconnect())
})

function cancelEdit() {
  const target = editor.value?.target
  editor.value = null
  target?.focus()
}

async function commitEdit(event) {
  if (event.isComposing) return
  const edit = editor.value
  editor.value = null
  if (!edit || editingDisabled.value || edit.value === edit.target.textContent) return
  const page = props.page
  const nodes = Array.from(preview.value.querySelectorAll('[data-text-id]'), node => ({
    id: node.dataset.textId, text: node.textContent,
  }))
  const patches = { [edit.id]: edit.value }
  saving.value = true
  emit('busy', true)
  try {
    const result = await api('/slides/patch-text', { method: 'POST', body: { svg: page.svg, patches } })
    if (props.page?.id === page.id && props.page.svg === page.svg) {
      emit('update', updateSlideText(props.page, result, nodes, patches))
    }
  } catch (error) {
    notify(error.message)
  } finally {
    saving.value = false
    emit('busy', false)
  }
}

function imageFailed() {
  problem.value = '无法显示幻灯片预览'
  emit('ready', false)
}
</script>

<template>
  <div class="slide-preview" :class="{ compact }">
    <template v-if="preview && !problem">
      <div ref="canvas" class="inline-svg" :class="{ 'can-edit': !editingDisabled }" :aria-label="'幻灯片画布 · ' + page.title"
           @click="beginEdit" @keydown.enter="beginEdit"></div>
      <input v-if="editor" ref="input" v-model="editor.value" type="text" class="inline-editor" aria-label="编辑幻灯片文字"
             :style="editor.style" maxlength="400" @blur="commitEdit" @keydown.enter.stop="commitEdit" @keydown.esc.prevent.stop="cancelEdit">
    </template>
    <img v-else-if="image && !problem" :src="image" :alt="page ? '幻灯片预览 · ' + page.title : '课件封面预览'"
         @load="emit('ready', true)" @error="imageFailed">
    <p v-else role="status">{{ problem || '正在绘制预览…' }}</p>
  </div>
</template>

<style scoped>
.slide-preview { position: relative; display: grid; place-items: center; aspect-ratio: 16/9; background: #f6f8f6; border: 1px solid #dce6df; border-radius: 9px; overflow: hidden; width: 100%; min-width: 0; }
.slide-preview.compact { border-radius: 5px; border-color: transparent; }
.slide-preview img { display: block; width: 100%; height: 100%; object-fit: contain; }
.slide-preview p { padding: 8px; margin: 0; font-size: 12px; color: #4b655a; text-align: center; }
.inline-svg { position: absolute; inset: 0; }
.inline-svg :deep(svg) { display: block; width: 100%; height: 100%; }
.can-edit :deep([data-text-id]) { cursor: text; pointer-events: bounding-box; }
.can-edit :deep([data-text-id]:is(:hover, :focus-visible)) { outline: 1px dashed #398160aa; outline-offset: 2px; }
.inline-editor { position: absolute; z-index: 1; box-sizing: border-box; margin: 0; padding: 0 5px; border: 1px solid #398160; border-radius: 3px; outline: 0; background: #fff; color: #1a362a; }
</style>
