<script setup>
import { computed, onDeactivated, onUnmounted, ref, watch } from 'vue'
import { api, downloadMedia, fetchMedia, markdown, notify } from './client'
import DraftPicker from './DraftPicker.vue'

const props = defineProps({ seed: Object })
const emit = defineEmits(['consume'])
const draftId = ref('')
const drafts = ref([])
const deck = ref(null)
const title = ref('')
const cues = ref([])
const selected = ref(1)
const jobId = ref('')
const job = ref(null)
const frameUrl = ref('')
const videoUrl = ref('')
const busy = ref('')
const legacy = ref('')
const deckPath = computed(() => deck.value ? '/micro/decks/' + deck.value.deckId : '')
const jobPath = computed(() => jobId.value ? '/micro/jobs/' + jobId.value : '')
const running = computed(() => ['queued','running'].includes(job.value?.status))
const activeCue = computed(() => cues.value.find(cue => cue.page === selected.value))
const duration = computed(() => cues.value.reduce((sum, cue) => sum + Number(cue.seconds), 0))

async function run(action, work) {
  if (busy.value) return
  busy.value = action
  try { await work() }
  catch (error) { notify(error.message) }
  finally { busy.value = '' }
}
run('load', async () => {
  drafts.value = await api('/drafts/micro')
})
// 等待草稿加载或上一次导入结束，再接收最新课件。
watch([() => props.seed, busy], ([seed, action]) => {
  if (!seed || action) return
  run('import', async () => {
    emit('consume')
    const result = await api('/micro/decks/from-slides', {method:'POST', body:seed})
    if (!props.seed || props.seed === seed) applyDeck(result)
  })
})

const video = ref(null)
function stopPlayback() {
  video.value?.pause()
  window.speechSynthesis?.cancel()
}
onDeactivated(stopPlayback)
onUnmounted(stopPlayback)

function preview(path, target, cleanup) {
  target.value = ''
  if (!path) return
  const controller = new AbortController()
  let href = ''
  cleanup(() => {
    controller.abort()
    if (href) URL.revokeObjectURL(href)
  })
  fetchMedia(path, controller.signal).then(blob => {
    if (controller.signal.aborted) return
    href = URL.createObjectURL(blob)
    target.value = href
  }).catch(error => { if (!controller.signal.aborted) notify(error.message) })
}
watch(() => deckPath.value ? deckPath.value + '/frames/' + selected.value : '', (path, _, cleanup) => preview(path, frameUrl, cleanup))
watch(() => job.value?.status === 'done' ? jobPath.value + '/file' : '', (path, _, cleanup) => preview(path, videoUrl, cleanup))
watch(jobPath, (path, _, cleanup) => {
  if (!path) return
  const controller = new AbortController()
  let timer
  cleanup(() => { controller.abort(); clearTimeout(timer) })
  async function refresh() {
    try {
      const next = await api(path, {signal:controller.signal})
      if (controller.signal.aborted) return
      job.value = next
      if (running.value) timer = setTimeout(refresh, 1300)
    } catch (error) {
      if (!controller.signal.aborted) {
        job.value = {status:'failed', message:error.message}
      }
    }
  }
  refresh()
})
function reset() {
  deck.value = null
  draftId.value = ''
  title.value = ''
  cues.value = []
  jobId.value = ''
  job.value = null
  legacy.value = ''
}
function applyDeck(value) {
  reset()
  deck.value = value
  title.value = value.title
  cues.value = value.pages.map(({page, narration, caption, seconds}) => ({page, narration, caption, seconds}))
  selected.value = cues.value[0].page
}
function importPpt(event) {
  const file = event.target.files[0]
  event.target.value = ''
  if (!file) return
  if (file.size > 10 * 1024 * 1024) return notify('课件文件上限 10 MB')
  const body = new FormData()
  body.append('file', file)
  run('import', async () => applyDeck(await api('/micro/decks', {method:'POST', body})))
}
function open(draft) {
  reset()
  draftId.value = draft.id
  title.value = draft.title
  if (!draft.data?.deck) {
    legacy.value = draft.content
    return
  }
  deck.value = draft.data.deck
  cues.value = draft.data.cues.map(cue => ({...cue}))
  selected.value = cues.value[0].page
  jobId.value = draft.data.jobId || ''
}
function suggest() {
  run('narration', async () => {
    const proposed = await api(deckPath.value + '/narration', {method:'POST'})
    const pages = new Map(proposed.cues.map(cue => [cue.page, cue]))
    cues.value = cues.value.map(cue => pages.get(cue.page) || cue)
    notify('旁白已更新，可逐页校对')
  })
}
function move(offset) {
  const index = cues.value.findIndex(cue => cue.page === selected.value)
  const target = index + offset
  if (target < 0 || target >= cues.value.length) return
  const [cue] = cues.value.splice(index, 1)
  cues.value.splice(target, 0, cue)
}
function listen() {
  if (!window.speechSynthesis) return notify('当前浏览器不支持试听')
  speechSynthesis.cancel()
  const utterance = new SpeechSynthesisUtterance(activeCue.value.narration)
  utterance.lang = 'zh-CN'
  speechSynthesis.speak(utterance)
}
function stopVoice() {
  window.speechSynthesis?.cancel()
}
function pageTitle(page) {
  return deck.value.pages.find(item => item.page === page)?.title || '第 ' + page + ' 页'
}
async function saveDraft() {
  const saved = await api('/drafts/micro', {method:'POST', body:{
    id:draftId.value, title:title.value,
    content:cues.value.map(cue => pageTitle(cue.page) + ' · ' + cue.seconds + ' 秒').join('\n'),
    data:{deck:deck.value, cues:cues.value, jobId:jobId.value},
  }})
  draftId.value = saved.id
  drafts.value = [saved, ...drafts.value.filter(item => item.id !== saved.id)]
}
function render() {
  run('render', async () => {
    const next = await api(deckPath.value + '/jobs', {method:'POST', body:{cues:cues.value}})
    job.value = next
    jobId.value = next.jobId
    await saveDraft()
  })
}
</script>

<template>
  <section class="page-content">
    <div class="page-heading">
      <div><h1>微课制作</h1><p>使用 PPT 原页制作画面，编辑旁白、字幕和播放时长。</p></div>
      <div class="toolbar">
        <DraftPicker :drafts="drafts" :disabled="!!busy" @open="open"/>
        <button class="button" :disabled="!!busy" @click="reset">新建</button>
      </div>
    </div>
    <section v-if="!deck" class="panel task-form">
      <fieldset class="task-fields" :disabled="!!busy">
        <label>导入 PPTX（最多 30 页）
          <input type="file" accept=".pptx" @change="importPpt">
        </label>
      </fieldset>
      <p v-if="busy" role="status">正在准备微课素材…</p>
      <div v-if="legacy" class="markdown" v-html="markdown(legacy)"/>
    </section>
    <div v-else class="task-grid">
      <section class="panel task-form">
        <h2>课件与镜头</h2>
        <fieldset class="task-fields" :disabled="!!busy || running">
          <label>微课标题<input v-model="title" maxlength="160"></label>
          <div class="toolbar">
            <button class="button" @click="suggest">{{ busy === 'narration' ? '正在生成…' : '生成逐页旁白' }}</button>
            <button class="button" @click="run('save', async () => { await saveDraft(); notify('已保存微课草稿') })">保存草稿</button>
          </div>
          <nav aria-label="微课镜头">
            <button v-for="(cue, index) in cues" :key="cue.page" class="draft-list" :aria-pressed="selected === cue.page" @click="selected = cue.page">
              {{ index + 1 }}. {{ pageTitle(cue.page) }}
              <small>{{ cue.seconds }} 秒</small>
            </button>
          </nav>
          <div class="toolbar">
            <button class="button small" :disabled="selected === cues[0].page" @click="move(-1)">上移当前页</button>
            <button class="button small" :disabled="selected === cues.at(-1).page" @click="move(1)">下移当前页</button>
          </div>
        </fieldset>
      </section>
      <section class="panel result">
        <h2>镜头预览</h2>
        <fieldset v-if="activeCue" class="task-fields" :disabled="!!busy || running">
          <img v-if="frameUrl" class="task-source-image" :src="frameUrl" :alt="pageTitle(selected)">
          <label>当前页时长（秒）<input v-model.number="activeCue.seconds" type="number" min="2" max="180"></label>
          <label>当前页旁白<textarea v-model="activeCue.narration" rows="4" maxlength="900"/></label>
          <label>当前页字幕<textarea v-model="activeCue.caption" rows="2" maxlength="480"/></label>
          <div class="toolbar">
            <button class="button" :disabled="!activeCue.narration.trim()" @click="listen">试听旁白</button>
            <button class="button" @click="stopVoice">停止试听</button>
            <button class="button primary" :disabled="!title.trim()" @click="render">合成视频 · {{ duration }} 秒</button>
          </div>
        </fieldset>
        <div v-if="job" class="task-fields" role="status">
          <p v-if="job.status === 'queued'">等待合成</p>
          <p v-if="job.status === 'running'">正在合成 {{ job.rendered || 0 }} / {{ job.pages }} 页</p>
          <p v-if="job.status === 'failed'">{{ job.message }}</p>
          <template v-if="job.status === 'done'">
            <h3>最近合成的作品 · {{ job.duration }} 秒</h3>
            <video ref="video" v-if="videoUrl" :src="videoUrl" class="micro-video" controls preload="metadata"/>
            <button class="button" @click="run('download', () => downloadMedia(jobPath + '/file', title, 'mp4'))">下载 MP4</button>
          </template>
        </div>
      </section>
    </div>
  </section>
</template>
