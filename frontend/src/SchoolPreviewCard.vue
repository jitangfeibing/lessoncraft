<script setup>
defineProps({ card: { type: Object, required: true }, active: Boolean, busy: Boolean })
defineEmits(['decide'])
</script>

<template>
  <section class="panel school-preview">
    <header>
      <strong>{{ card.title }}</strong>
      <span class="preview-status" :class="card.status">{{ card.statusLabel }}</span>
    </header>
    <dl v-if="card.rows?.length">
      <div v-for="row in card.rows" :key="row.label">
        <dt>{{ row.label }}</dt><dd>{{ row.value }}</dd>
      </div>
    </dl>
    <dl v-if="card.changes?.length" class="preview-changes">
      <div v-for="change in card.changes" :key="change.label">
        <dt>{{ change.label }}</dt>
        <dd>{{ change.before }} <span aria-label="改为">→</span> <strong>{{ change.after }}</strong></dd>
      </div>
    </dl>
    <footer v-if="active && card.status === 'pending'">
      <span class="muted">{{ card.hint }}</span>
      <button class="button small primary" type="button" :disabled="busy" @click="$emit('decide', 'confirm')">确认</button>
      <button class="button small" type="button" :disabled="busy" @click="$emit('decide', 'cancel')">取消</button>
    </footer>
  </section>
</template>

<style scoped>
.school-preview{padding:16px;max-width:580px;font-size:14px;overflow-wrap:anywhere}
header,footer{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
header{justify-content:space-between;font-size:16px}
.preview-status{font-size:12px;font-weight:600;padding:4px 9px;border-radius:14px;color:var(--sub);background:#eff1f0}
.pending{color:#8d5616;background:#fff1d5}
.confirmed{color:var(--brand);background:var(--accent)}
.expired{color:#865c43;background:#f5eae1}
dl{display:grid;gap:7px;margin:14px 0 0}
dl div{display:grid;grid-template-columns:minmax(5em,25%) 1fr;gap:10px;line-height:1.6}
dt{color:var(--sub)}
dd{margin:0;white-space:pre-wrap}
.preview-changes{background:var(--surface);border-radius:9px;padding:10px}
dd strong{color:var(--brand)}
dd span{color:var(--muted);margin:0 4px}
footer{border-top:1px solid var(--line);margin-top:14px;padding-top:12px}
footer span{margin-right:auto}
</style>
