<script setup>
import { computed, onActivated, onDeactivated, onBeforeUnmount, onMounted, ref } from 'vue'
import { ArrowUp, FileText, History, ImagePlus, LayoutTemplate, Paperclip, Presentation, X } from 'lucide-vue-next'
import { extract, notify } from './client'

const props = defineProps({ busy: Boolean })
const prompt = defineModel('prompt', { type: String, default: '' })
const sourceText = defineModel('sourceText', { type: String, default: '' })
const sourceName = defineModel('sourceName', { type: String, default: '' })
const images = defineModel('images', { type: Array, required: true })
const emit = defineEmits(['send', 'blank', 'history'])

const filePicker = ref(null)
const composer = ref(null)
const importing = ref(false)
const dropping = ref(false)
const locked = computed(() => props.busy || importing.value)
const canSend = computed(() => !locked.value && Boolean(prompt.value.trim() || sourceText.value.trim() || images.value.length))
const imageLimit = 4
const imageTypes = { 'image/png': 'png', 'image/jpeg': 'jpg', 'image/webp': 'webp' }
const steps = ['发课题或传图文素材', '对话敲定分级大纲', '选定成套视觉主题', '实时生稿与对话精修']
const examples = [
  ['《一着惊海天》新授课', '为八年级语文《一着惊海天》做一节新授课 PPT，突出着舰现场细节和新闻特写的写法，安排小组赏析。'],
  ['《圆的周长与面积》数学', '为六年级数学《圆的周长与面积》做一份课件，加入测量实验、公式推导和一道随堂练习。'],
  ['《光伏发电与输电》物理', '为高二物理《光伏发电与输电》做一份课件，用流程图讲清发电、逆变、升压和输电。'],
]

function pickExample(text) {
  prompt.value = text
  composer.value?.focus()
}

async function importDocument(file) {
  importing.value = true
  try {
    const content = await extract(file)
    if (!content?.trim()) return notify('文档中没有可提取的文字')
    sourceText.value = content
    sourceName.value = file.name
  } catch (error) {
    notify(error.message)
  } finally {
    importing.value = false
  }
}

function addImages(files) {
  for (const file of files) {
    if (images.value.length >= imageLimit) {
      notify('最多添加 4 张图片')
      return
    }
    if (file.size > 5 * 1024 * 1024) {
      notify('每张图片需在 5 MB 以内')
      continue
    }
    const name = /\.(png|jpe?g|webp)$/i.test(file.name) ? file.name : `图片-${images.value.length + 1}.${imageTypes[file.type]}`
    const attachment = name === file.name ? file : new File([file], name, { type: file.type })
    const url = URL.createObjectURL(attachment)
    images.value.push({ id: url, file: attachment, name, url, asset: '', error: '' })
  }
}

function receiveFiles(files) {
  if (locked.value || !files.length) return
  const photos = files.filter(file => /\.(png|jpe?g|webp)$/i.test(file.name) || Object.hasOwn(imageTypes, file.type))
  const document = files.find(file => /\.(docx|pdf|md|txt)$/i.test(file.name))
  if (photos.length) addImages(photos)
  if (document) void importDocument(document)
  if (!photos.length && !document) notify('请选择 PNG、JPEG、WebP 图片或 Word、PDF、Markdown、TXT 文档')
}

function importFile(event) {
  receiveFiles(Array.from(event.target.files))
  event.target.value = ''
}

function onDrop(event) {
  dropping.value = false
  receiveFiles(Array.from(event.dataTransfer.files))
}

function onDragLeave(event) {
  if (!(event.relatedTarget instanceof Node) || !event.currentTarget.contains(event.relatedTarget)) dropping.value = false
}

function onPaste(event) {
  const clipboard = event.clipboardData
  if (!clipboard || locked.value || event.defaultPrevented) return
  const files = Array.from(clipboard.files).filter(file => Object.hasOwn(imageTypes, file.type))
  if (!files.length) return
  if (!event.clipboardData.getData('text/plain')) event.preventDefault()
  addImages(files)
}

const listenPaste = () => window.addEventListener('paste', onPaste)
const stopPaste = () => window.removeEventListener('paste', onPaste)
onMounted(listenPaste)
onActivated(listenPaste)
onDeactivated(stopPaste)
onBeforeUnmount(stopPaste)

function removeImage(image) {
  if (image.url) URL.revokeObjectURL(image.url)
  images.value = images.value.filter(item => item.id !== image.id)
}

function clearSource() {
  sourceText.value = ''
  sourceName.value = ''
}

function submit() {
  if (canSend.value) emit('send')
}

function onEnter(event) {
  if (event.isComposing || event.shiftKey) return
  event.preventDefault()
  submit()
}
</script>

<template>
  <div class="ppt-start">
    <header class="welcome">
      <span class="welcome-mark"><Presentation :size="25" :stroke-width="1.65"/></span>
      <h1>今天准备讲哪一课？</h1>
      <p>发来课题、教案或课堂照片，和助手一起把它们做成课件。</p>
    </header>

    <ol class="start-guide" aria-label="制作流程">
      <li v-for="(label, index) in steps" :key="label"><strong>{{ index + 1 }}.</strong> {{ label }}</li>
    </ol>

    <form class="start-composer" :class="{ dropping }" @submit.prevent="submit"
          @dragover.prevent="dropping = !locked" @dragleave="onDragLeave"
          @drop.prevent="onDrop">
      <textarea ref="composer" v-model="prompt" :disabled="locked" maxlength="2000" rows="3"
                aria-label="课件制作要求" placeholder="例如，为八年级语文设计一堂新授课，加入一次小组讨论……"
                @keydown.enter="onEnter"></textarea>
      <div v-if="sourceText" class="source-chip">
        <FileText :size="15"/>
        <span :title="sourceName">{{ sourceName }} · {{ sourceText.length.toLocaleString('zh-CN') }} 字</span>
        <button type="button" class="icon-btn" aria-label="清除已导入文档" :disabled="locked" @click="clearSource"><X :size="13"/></button>
      </div>
      <ul v-if="images.length" class="attachments" aria-label="课堂图片">
        <li v-for="image in images" :key="image.id" class="attachment">
          <img v-if="image.url" :src="image.url" :alt="image.name">
          <span v-else class="attachment-placeholder"><ImagePlus :size="23"/></span>
          <div class="attachment-detail">
            <span :title="image.name">{{ image.name }}</span>
            <small v-if="image.error" class="attachment-error" role="status">{{ image.error }}</small>
          </div>
          <button type="button" class="icon-btn" :aria-label="'移除 ' + image.name" :disabled="locked" @click="removeImage(image)"><X :size="13"/></button>
        </li>
      </ul>
      <div class="composer-actions">
        <div class="attachment-actions">
          <button type="button" class="button bare" :disabled="locked" @click="filePicker?.click()">
            <Paperclip :size="16"/>{{ importing ? '正在解析文档…' : '添加图文素材' }}
          </button>
          <small>可拖入或粘贴图片 · {{ images.length }}/{{ imageLimit }}</small>
        </div>
        <button type="submit" class="button primary" :disabled="!canSend">{{ busy ? '正在处理…' : '发送' }} <ArrowUp :size="17"/></button>
      </div>
      <input ref="filePicker" type="file" hidden multiple accept=".docx,.pdf,.md,.txt,.png,.jpg,.jpeg,.webp" @change="importFile">
    </form>

    <div class="examples" aria-label="课件示例">
      <button v-for="[label, text] in examples" :key="label" type="button" :disabled="locked" @click="pickExample(text)">{{ label }}</button>
    </div>
    <div class="secondary">
      <button type="button" class="button bare" :disabled="locked" @click="emit('history')"><History :size="15"/>历史草稿</button>
      <button type="button" class="button bare" :disabled="locked" @click="emit('blank')"><LayoutTemplate :size="15"/>直接进入空白画布</button>
    </div>
  </div>
</template>

<style scoped>
.ppt-start { min-height: calc(100dvh - 142px); max-width: 770px; margin: 0 auto; display: flex; flex-direction: column; justify-content: center; gap: 20px; padding: 28px 0 54px; }
.welcome { display: grid; justify-items: center; gap: 12px; text-align: center; margin-bottom: 6px; }
.welcome-mark { display: grid; place-items: center; width: 54px; height: 54px; background: #e4f1e8; color: var(--brand); border-radius: 17px; }
.welcome h1 { font-size: clamp(27px, 4vw, 42px); letter-spacing: -.045em; color: #1a362a; }
.welcome p { line-height: 1.65; font-size: 14px; color: var(--sub); }
.start-guide { list-style: none; padding: 7px 5px; display: flex; justify-content: center; flex-wrap: wrap; gap: 5px 10px; color: var(--sub); font-size: 12px; }
.start-guide li { white-space: nowrap; }
.start-guide li:not(:last-child)::after { content: '→'; color: #87a895; margin-left: 10px; }
.start-guide strong { color: var(--brand); }
.start-composer { display: grid; gap: 12px; padding: 14px 16px; background: #fff; border: 1px solid #d9e7dd; border-radius: 19px; box-shadow: 0 18px 48px #2443330d; }
.start-composer:focus-within { border-color: #86ae98; }
.start-composer.dropping { background: #f1faf3; outline: 2px dashed #86ae98; outline-offset: 2px; }
.start-composer textarea { resize: vertical; border: 0; background: transparent; color: var(--ink); padding: 6px 5px 0; min-height: 82px; line-height: 1.65; }
.start-composer textarea:focus { outline: 0; }
.composer-actions { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.composer-actions .bare, .secondary { color: var(--sub); }
.source-chip { display: flex; align-items: center; gap: 7px; justify-self: start; min-width: 0; max-width: 100%; color: #245b42; background: #edf5ee; border-radius: 9px; padding: 2px 5px 2px 9px; font-size: 12px; }
.source-chip span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.attachment-actions { display: flex; align-items: center; flex-wrap: wrap; gap: 3px 8px; }
.attachment-actions small { color: var(--sub); font-size: 11px; }
.attachments { margin: 0; list-style: none; padding: 0; display: grid; grid-template-columns: repeat(auto-fit, minmax(min(100%, 225px), 1fr)); gap: 8px; }
.attachment { display: grid; grid-template-columns: 58px minmax(0, 1fr) 24px; align-items: center; gap: 8px; padding: 6px; border: 1px solid var(--line); border-radius: 9px; background: #f8fbf8; }
.attachment img, .attachment-placeholder { width: 58px; height: 54px; object-fit: cover; border-radius: 5px; background: #e9f2eb; }
.attachment-placeholder { display: grid; place-items: center; color: var(--brand); }
.attachment-detail { display: grid; gap: 4px; min-width: 0; font-size: 12px; }
.attachment-detail > span { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
.attachment-error { color: #982d2d; overflow-wrap: anywhere; }
.examples, .secondary { display: flex; justify-content: center; flex-wrap: wrap; gap: 8px; }
.examples button { background: #fff; border: 1px solid var(--line); border-radius: 999px; padding: 7px 12px; font-size: 13px; color: var(--sub); }
.examples button:hover:enabled { background: var(--accent); color: var(--brand); }
.secondary { margin-top: 5px; }
</style>
