<script setup>
import { computed, ref, watch } from 'vue'
import { Image, MessageSquare, Sparkles, Type, Upload } from 'lucide-vue-next'
import { api, notify, uploadSlideImage } from './client'
import { setSlideImage, slideImageSlots } from './slideSvg'

const props = defineProps({
  page: Object,
  disabled: Boolean,
  imageReady: Boolean,
})
const emit = defineEmits(['update', 'busy'])
const tab = ref('')
const active = ref('')
const legacyTab = { id: 'text', label: '快速改字', icon: Type }
const pageTabs = [
  { id: 'image', label: '本页配图', icon: Image },
  { id: 'notes', label: '教师讲稿', icon: MessageSquare },
]
const tabs = computed(() => props.page?.svg?.trim() ? pageTabs : [legacyTab, ...pageTabs])
const locked = computed(() => props.disabled || Boolean(active.value))

const legacyText = ref({ title: '', focus: '', points: '' })
const notes = ref('')
const filePicker = ref(null)
const slotId = ref('')
const imagePrompt = ref('')
const imageCaption = ref('')
const slots = computed(() => {
  if (!props.page || props.page.illustration) return []
  try {
    return slideImageSlots(props.page)
  } catch {
    return []
  }
})
const slot = computed(() => slots.value.find(image => image.slot === slotId.value))

function toggle(id) {
  tab.value = tab.value === id ? '' : id
}

watch(() => [props.page?.id, props.page?.title, props.page?.focus, props.page?.points, props.page?.notes], () => {
  const page = props.page
  legacyText.value = { title: page?.title || '', focus: page?.focus || '', points: (page?.points || []).join('\n') }
  notes.value = Array.isArray(page?.notes) ? page.notes.join('\n') : (page?.notes || '')
}, { immediate: true })

watch(() => props.page?.id, () => { slotId.value = slots.value[0]?.slot || '' }, { immediate: true })
watch(slot, (image) => {
  imagePrompt.value = image?.prompt || ''
  imageCaption.value = image?.caption || ''
}, { immediate: true })

watch(tabs, (items) => {
  if (tab.value && !items.some(item => item.id === tab.value)) tab.value = ''
})

function applyLegacyText() {
  if (locked.value || !props.page) return
  const { title, focus, points } = legacyText.value
  const lines = points.split('\n').map(text => text.trim()).filter(Boolean)
  if (lines.length > 10) return notify('每页最多填写 10 条要点')
  emit('update', { ...props.page, title: title.trim() || props.page.title, focus, points: lines })
}

function saveNotes() {
  if (locked.value || !props.page || notes.value === (props.page.notes || '')) return
  emit('update', { ...props.page, notes: notes.value })
}

async function applyImage(file) {
  if (!props.page || locked.value) return
  const page = props.page
  const id = slotId.value || ('SLOT_' + crypto.randomUUID().slice(0, 8))
  const prompt = imagePrompt.value.trim() || ('为「' + page.title + '」制作无字课堂教学配图')
  const caption = imageCaption.value.trim()
  active.value = 'image'
  emit('busy', true)
  try {
    const asset = file
      ? await uploadSlideImage(file)
      : (await api('/slides/image', { method: 'POST', body: { prompt } })).asset
    const updatedPage = setSlideImage(page, id, asset, prompt, caption)
    if (!file && !page.svg?.trim()) updatedPage.visualKind = 'ai_image'
    emit('update', updatedPage)
    slotId.value = id
    notify('已更新本页配图')
  } catch (error) {
    notify(error.message)
  } finally {
    active.value = ''
    emit('busy', false)
  }
}

function chooseFile(event) {
  const file = event.target.files[0]
  event.target.value = ''
  if (!file) return
  if (file.size > 5 * 1024 * 1024) return notify('配图文件上限为 5 MB')
  applyImage(file)
}
</script>

<template>
  <div class="slide-drawer">
    <div class="drawer-tabs" aria-label="当前页编辑工具">
      <button v-for="item in tabs" :key="item.id" type="button" class="button small bare"
              :aria-expanded="tab === item.id" :disabled="Boolean(active)" @click="toggle(item.id)">
        <component :is="item.icon" :size="15"/>{{ item.label }}
      </button>
    </div>

    <section v-if="tab && !page" class="drawer-body"><p>在顶部修改封面标题，或选中一页正文继续编辑。</p></section>
    <section v-else-if="tab === 'text'" class="drawer-body" aria-label="快速改字">
      <p v-if="page.illustration">此页为历史教学配图，暂不支持在此编辑。</p>
      <template v-else>
        <label>本页标题<input v-model="legacyText.title" :disabled="locked" maxlength="120"></label>
        <label>核心内容<textarea v-model="legacyText.focus" :disabled="locked" rows="2" maxlength="300"></textarea></label>
        <label>要点（每行一条）<textarea v-model="legacyText.points" :disabled="locked" rows="3"></textarea></label>
        <button type="button" class="button small primary" :disabled="locked" @click="applyLegacyText">应用改字</button>
      </template>
    </section>

    <section v-else-if="tab === 'image'" class="drawer-body" aria-label="本页配图">
      <p v-if="page.illustration">此页为历史教学配图，暂不支持在此编辑。</p>
      <template v-else>
        <div v-if="page.svg?.trim()" class="slot-list" aria-label="配图槽位">
          <button v-for="(item, index) in slots" :key="item.slot" type="button" class="button small" :aria-pressed="slotId === item.slot"
                  :disabled="locked" @click="slotId = item.slot">
            {{ item.caption || ('图片 ' + (index + 1)) }} · {{ item.asset ? '已配图' : '待配图' }}
          </button>
          <button type="button" class="button small" :aria-pressed="!slotId" :disabled="locked" @click="slotId = ''">新增槽位</button>
        </div>
        <label>画面描述<textarea v-model="imagePrompt" :disabled="locked" rows="2" maxlength="600" placeholder="说说这张图要呈现什么"></textarea></label>
        <label>图片说明<input v-model="imageCaption" :disabled="locked" maxlength="120" placeholder="可选"></label>
        <div class="slot-list">
          <button type="button" class="button small primary" :disabled="locked || !imageReady" @click="applyImage()">
            <Sparkles :size="14"/>{{ slot?.asset ? 'AI 重绘配图' : 'AI 生成配图' }}
          </button>
          <button type="button" class="button small" :disabled="locked" @click="filePicker?.click()"><Upload :size="14"/>上传本地图片</button>
        </div>
        <p v-if="active === 'image'" role="status">正在更新配图…</p>
        <p v-else-if="!imageReady">当前未配置配图模型，可以上传本地图片。</p>
        <input ref="filePicker" type="file" accept="image/png,image/jpeg,image/webp,image/gif" hidden @change="chooseFile">
      </template>
    </section>

    <section v-else-if="tab === 'notes'" class="drawer-body" aria-label="教师讲稿">
      <label>教师讲稿<textarea v-model="notes" :disabled="locked || !!page.illustration" rows="4" maxlength="1000" @change="saveNotes"
                           placeholder="填写授课提示或参考答案，导出后写入 PPT 演讲者备注。"></textarea></label>
    </section>
  </div>
</template>

<style scoped>
.slide-drawer { border-top: 1px solid var(--line); }
.drawer-tabs, .slot-list { display: flex; align-items: center; flex-wrap: wrap; gap: 5px; }
.drawer-tabs { padding-top: 9px; }
.drawer-tabs button { color: var(--sub); }
.drawer-tabs button[aria-expanded="true"], .slot-list button[aria-pressed="true"] { color: var(--brand); background: var(--accent); border-color: #c9ded0; }
.drawer-body { display: grid; gap: 8px; max-height: min(34vh, 320px); overflow: auto; margin-top: 9px; padding: 3px 3px 5px; scrollbar-width: thin; }
.drawer-body label { display: grid; gap: 4px; font-size: 12px; color: var(--sub); }
.drawer-body :is(textarea, input:not([type="file"])) { width: 100%; min-width: 0; padding: 6px 8px; border: 1px solid var(--line); border-radius: 7px; background: #fcfdfc; color: var(--ink); font-size: 13px; }
.drawer-body textarea { resize: vertical; }
.drawer-body > .button { justify-self: start; }
.drawer-body p { color: var(--sub); font-size: 12px; line-height: 1.55; }
</style>
