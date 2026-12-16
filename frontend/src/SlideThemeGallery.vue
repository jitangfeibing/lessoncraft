<script setup>
import { computed, ref } from 'vue'
import { Check } from 'lucide-vue-next'

const props = defineProps({
  templates: { type: Array, default: () => [] },
  suggestedTheme: String,
  disabled: Boolean,
})
const theme = defineModel({ type: String, required: true })
const pageTypes = ['封面', '内页', '图表页']
const categoryOrder = ['语文人文', '理科探究', '新授讲学', '公开示范', '创意工坊', '汇报展示']
const category = ref('')
const previewPage = ref(0)
const categories = computed(() => categoryOrder.filter(item => props.templates.some(t => t.category === item)))
const shown = computed(() => props.templates.filter(t => !category.value || t.category === category.value))

function previewImage(template) {
  return 'data:image/svg+xml,' + encodeURIComponent(template.previews?.[previewPage.value] || template.preview || '')
}
</script>

<template>
  <section class="theme-gallery" aria-label="课件主题库">
    <div class="gallery-filters">
      <div class="filter-row" role="group" aria-label="主题分类">
        <button v-for="item in ['', ...categories]" :key="item" type="button" :aria-pressed="category === item"
                @click="category = item">{{ item || '全部' }}</button>
      </div>
      <div class="filter-row page-types" role="group" aria-label="预览页型">
        <button v-for="(label, index) in pageTypes" :key="label" type="button" :aria-pressed="previewPage === index"
                @click="previewPage = index">{{ label }}</button>
      </div>
    </div>
    <div class="theme-grid">
      <button v-for="item in shown" :key="item.id" class="theme-card" type="button" :aria-pressed="theme === item.id"
              :disabled="disabled" @click="theme = item.id">
        <span class="theme-image">
          <img :src="previewImage(item)" :alt="item.name + ' · ' + pageTypes[previewPage]" loading="lazy">
          <span v-if="theme === item.id" class="selected-mark" aria-hidden="true"><Check :size="13"/></span>
        </span>
        <span class="theme-info">
          <strong>{{ item.name }} <small v-if="item.id === suggestedTheme" class="recommended">推荐</small></strong>
          <small>{{ item.description }}</small>
        </span>
      </button>
    </div>
  </section>
</template>

<style scoped>
.theme-gallery { padding: 13px 16px; background: #f8fbf8; min-width: 0; }
.gallery-filters, .filter-row { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; }
.gallery-filters { justify-content: space-between; gap: 8px; margin-bottom: 12px; }
.filter-row button { border: 0; background: transparent; padding: 6px 8px; border-radius: 6px; color: var(--sub); font-size: 12px; }
.filter-row button[aria-pressed="true"] { background: #e1eee5; color: var(--brand); font-weight: 700; }
.page-types { background: #edf3ee; padding: 3px; border-radius: 8px; }
.page-types button[aria-pressed="true"] { background: #fff; box-shadow: 0 1px 3px #27473721; }
.theme-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(min(100%, 166px), 1fr)); gap: 10px; max-height: 435px; overflow: auto; scrollbar-width: thin; padding: 1px 3px 3px 1px; }
.theme-card { min-width: 0; display: grid; align-content: start; gap: 8px; padding: 6px; text-align: left; border: 1px solid var(--line); border-radius: 10px; background: #fff; }
.theme-card:hover:enabled { border-color: #86ae98; }
.theme-card[aria-pressed="true"] { border-color: var(--brand); box-shadow: 0 0 0 1px var(--brand); }
.theme-image { display: block; position: relative; width: 100%; aspect-ratio: 16/9; border-radius: 5px; overflow: hidden; background: #edf3ee; }
.theme-image img { display: block; width: 100%; height: 100%; object-fit: contain; }
.selected-mark { position: absolute; display: grid; place-items: center; top: 6px; right: 6px; width: 22px; height: 22px; border-radius: 50%; color: var(--brand); background: var(--accent); }
.theme-info { display: grid; gap: 4px; padding: 1px 4px 4px; }
.theme-info strong { font-size: 13px; }
.theme-info small { color: var(--sub); font-size: 12px; line-height: 1.45; }
.theme-info .recommended { border-radius: 99px; padding: 2px 6px; color: var(--brand); background: var(--accent); font-size: 10px; white-space: nowrap; }
</style>
