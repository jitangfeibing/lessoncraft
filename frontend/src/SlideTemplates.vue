<script setup>
import { computed } from 'vue'

const props = defineProps({ templates: Array, disabled: Boolean })
const selection = defineModel({ type: String, required: true })
const visible = computed(() => props.templates || [])
</script>

<template>
  <fieldset class="slide-templates" :disabled="disabled">
    <legend>模板库</legend>
    <div class="template-list">
      <label v-for="template in visible" :key="template.id" class="template-option">
        <input v-model="selection" type="radio" name="slide-template" :value="template.id">
        <img :src="'data:image/svg+xml,' + encodeURIComponent(template.preview)" alt="">
        <span><strong>{{ template.name }}</strong><small>{{ template.description }}</small></span>
      </label>
    </div>
  </fieldset>
</template>

<style scoped>
.slide-templates { border:0; padding:0; margin:14px 0 0; min-width:0; }
.slide-templates legend { margin-bottom:7px; font-size:13px; font-weight:600; }
.template-list { display:grid; grid-template-columns:repeat(2,minmax(0,1fr)); gap:8px; }
.template-option { position:relative; display:grid; gap:5px; padding:5px; border:1px solid #dce6df; border-radius:8px; cursor:pointer; }
.template-option:has(:checked) { border-color:#347154; box-shadow:inset 0 0 0 1px #347154; background:#f2f8f3; }
.template-option:has(:focus-visible) { outline:2px solid #56866f; outline-offset:2px; }
.template-option input { position:absolute; top:9px; left:9px; margin:0; accent-color:#347154; }
.template-option img { display:block; width:100%; aspect-ratio:16/9; border:1px solid #dce6df; border-radius:4px; }
.template-option span { padding:0 3px 3px; }
.template-option strong,.template-option small { display:block; }
.template-option strong { color:var(--ink); font-size:13px; }
.template-option small { color:#4b655a; font-size:11px; line-height:1.4; }
@media (max-width:410px) { .template-list { grid-template-columns:1fr; } }
</style>
