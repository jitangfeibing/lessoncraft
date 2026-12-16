<script setup>
import { computed, ref } from 'vue'
import SlidePreview from './SlidePreview.vue'
import SlideRevision from './SlideRevision.vue'
import SlideTableFields from './SlideTableFields.vue'
import { mode } from './client'

const props = defineProps({ title:String, grade:String, outline:String, template:String, layouts:Object, roleLayouts:Object, disabled:Boolean })
const pages = defineModel({ type:Array, required:true })
const selection = ref('cover')
const revising = ref(false)
const cover = computed(() => selection.value === 'cover')
const index = computed(() => Math.max(0, pages.value.findIndex(page => page.id === selection.value)))
const page = computed(() => pages.value[index.value])
const layout = computed(() => page.value.layout || props.roleLayouts?.[page.value.role] || 'concept')
const roleByLayout = {concept:'讲解', steps:'活动', compare:'讲解', experiment:'活动', example:'例题', practice:'练习', summary:'小结'}
const fieldNames = {
  concept:['核心概念或公式','讲解要点','提问或检查'],
  steps:['目标或操作要求','操作步骤','课堂任务'],
  compare:['比较结论','左侧内容','右侧内容'],
  experiment:['实验要求和时间','实验步骤','观察与讨论'],
  example:['例题题干','解题步骤','追问'],
  practice:['练习题干','解题提示','作答要求'],
  summary:['本课结论','回顾要点','延伸任务'],
}
const fields = computed(() => fieldNames[layout.value])

function update(changes) {
  pages.value = pages.value.map((item, position) => position === index.value ? {...item, ...changes} : item)
}

function move(offset) {
  const reordered = [...pages.value]
  const [current] = reordered.splice(index.value, 1)
  reordered.splice(index.value + offset, 0, current)
  selection.value = current.id
  pages.value = reordered
}

function editLines(field, value) {
  update({[field]:value.split('\n')})
}
function changeLayout(value) {
  const role = value === 'steps' && page.value.role === '目标' ? '目标' : roleByLayout[value]
  update({layout:value, role})
}
function changeLabel(position, value) {
  const labels = page.value.labels?.slice() || []
  while (labels.length < 2) labels.push('')
  labels[position] = value
  update({labels})
}

function removeIllustration() {
  pages.value = pages.value.filter(item => item.id !== selection.value)
  selection.value = 'cover'
}
</script>

<template>
  <div v-if="page" class="slide-draft">
    <nav class="slide-pages" aria-label="幻灯片列表">
      <button type="button" :aria-current="cover ? 'page' : undefined" @click="selection = 'cover'">封面</button>
      <button v-for="(item, position) in pages" :key="item.id" type="button"
              :aria-current="!cover && index === position ? 'page' : undefined" @click="selection = item.id">
        {{ position + 2 }}. {{ item.title || '未命名' }}
      </button>
    </nav>
    <SlidePreview :page="cover ? null : page" :title="title" :grade="grade" :template="template"/>
    <template v-if="!cover">
      <div class="toolbar slide-order">
        <span>第 {{ index + 2 }} 页 · {{ page.role }}</span>
        <button type="button" class="button small" :disabled="disabled || index === 0" @click="move(-1)">上移</button>
        <button type="button" class="button small" :disabled="disabled || index === pages.length - 1" @click="move(1)">下移</button>
        <button v-if="page.illustration" type="button" class="button small" :disabled="disabled || pages.length <= 1" @click="removeIllustration">移除配图页</button>
        <button v-else type="button" class="button small" :disabled="disabled || mode.mode !== 'model'"
                :title="mode.mode === 'model' ? '' : '配置 DeepSeek 后可以生成修订建议'" @click="revising = true">单页 AI 优化</button>
      </div>
      <p v-if="page.illustration">此页为历史教学配图，暂不支持在此编辑。</p>
      <div v-else class="field-grid slide-fields">
        <label class="field"><span>本页标题</span><input :value="page.title" :disabled="disabled" maxlength="120" @input="update({title:$event.target.value})"></label>
        <label v-if="layouts" class="field"><span>页型</span><select :value="layout" :disabled="disabled" @change="changeLayout($event.target.value)">
          <option v-for="(label, key) in layouts" :key="key" :value="key">{{ label }}</option>
        </select></label>
        <label class="field wide"><span>{{ fields[0] }}</span><input :value="page.focus || ''" :disabled="disabled" maxlength="300" @input="update({focus:$event.target.value})"></label>
        <template v-if="layout === 'compare'">
          <label class="field"><span>左侧标题</span><input :value="page.labels?.[0] || ''" :disabled="disabled" @input="changeLabel(0, $event.target.value)"></label>
          <label class="field"><span>右侧标题</span><input :value="page.labels?.[1] || ''" :disabled="disabled" @input="changeLabel(1, $event.target.value)"></label>
        </template>
        <label class="field"><span>{{ fields[1] }}</span><textarea :value="page.points.join('\n')" :disabled="disabled" rows="3" placeholder="每行一条" @input="editLines('points', $event.target.value)"></textarea></label>
        <label class="field"><span>{{ fields[2] }}</span><textarea :value="page.tasks.join('\n')" :disabled="disabled" rows="3" placeholder="每行一条" @input="editLines('tasks', $event.target.value)"></textarea></label>
        <label v-if="layout === 'concept'" class="field"><span>图示</span><select :value="page.diagram || ''" :disabled="disabled" @change="update({diagram:$event.target.value || null})">
          <option value="">无图示</option><option value="circle">圆的半径与直径</option>
        </select></label>
        <div v-if="layout === 'experiment'" class="wide">
          <SlideTableFields v-if="page.table" :model-value="page.table" :disabled="disabled" @update:model-value="update({table:$event})"/>
          <button v-else type="button" class="button small" :disabled="disabled" @click="update({table:{headers:['项目','观察结果'], rows:[['','']]}})">添加记录表</button>
        </div>
        <label class="field"><span>资料出处</span><input :value="page.source || ''" :disabled="disabled" maxlength="240" @input="update({source:$event.target.value})"></label>
        <label class="field wide"><span>教师讲稿或答案</span><textarea :value="page.notes || ''" :disabled="disabled" rows="2" maxlength="1000" @input="update({notes:$event.target.value})"></textarea></label>
      </div>
      <SlideRevision v-if="revising" :page="page" :template="template" :title="title" :grade="grade" :outline="outline"
                     :previous-title="pages[index - 1]?.title" :next-title="pages[index + 1]?.title"
                     @adopt="update($event)" @close="revising = false"/>
    </template>
  </div>
</template>

<style scoped>
.slide-pages { display:flex; gap:6px; overflow-x:auto; margin-bottom:12px; padding-bottom:3px; }
.slide-pages button { flex:none; max-width:14em; padding:6px 10px; border:1px solid #dfe8e1; border-radius:6px; background:#fff; color:#304840; font-size:12px; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
.slide-pages button[aria-current] { background:#e4f0e8; border-color:#b5d1be; }
.slide-order { margin:12px 0; flex-wrap:wrap; }
.slide-order span { margin-right:auto; font-size:12px; color:#496358; }
.slide-fields .field { min-width:0; }
.slide-fields .wide { grid-column:1/-1; }
</style>
