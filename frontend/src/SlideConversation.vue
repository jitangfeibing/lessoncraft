<script setup>
import { computed, nextTick, ref, watch } from 'vue'
import { ArrowUp, Sparkles } from 'lucide-vue-next'

const props = defineProps({
  title: String,
  messages: { type: Array, required: true },
  suggestions: { type: Array, default: () => [] },
  pending: String,
  placeholder: String,
  limit: { type: Number, default: 2000 },
  disabled: Boolean,
})
const emit = defineEmits(['send'])
const instruction = ref('')
const flow = ref(null)
const blocked = computed(() => props.disabled || Boolean(props.pending))

function send(text) {
  const content = text.trim()
  if (!content || blocked.value) return
  instruction.value = ''
  emit('send', content)
}

function onEnter(event) {
  if (event.isComposing || event.shiftKey) return
  event.preventDefault()
  send(instruction.value)
}

watch(() => [props.messages, props.pending], async () => {
  await nextTick()
  if (flow.value) flow.value.scrollTop = flow.value.scrollHeight
}, { immediate: true, deep: true })
</script>

<template>
  <aside class="slide-chat panel">
    <header class="chat-heading">
      <span class="assistant-mark"><Sparkles :size="16"/></span>
      <h2>{{ title }}</h2>
      <slot name="header"/>
    </header>

    <div ref="flow" class="chat-flow" role="log" aria-live="polite" :aria-label="title">
      <p v-if="!messages.length && !pending" class="chat-empty"><slot name="empty"/></p>
      <article v-for="(message, index) in messages" :key="index" class="turn" :class="message.role">
        <p>{{ message.content }}</p>
        <small v-if="message.undone">本轮修改已撤销</small>
        <small v-else-if="message.updatedPages?.length">已更新 {{ message.updatedPages.map(page => '第 ' + page + ' 页').join('、') }}</small>
        <small v-else-if="message.updatedPages">本轮未更新页面</small>
        <small v-for="warning in message.warnings" :key="warning" class="turn-warning">{{ warning }}</small>
      </article>
      <p v-if="pending" class="pending" role="status">{{ pending }}</p>
    </div>

    <div class="chat-bottom">
      <div v-if="suggestions.length" class="suggestions" aria-label="快捷建议">
        <button v-for="suggestion in suggestions" :key="suggestion" type="button" :disabled="blocked" @click="send(suggestion)">{{ suggestion }}</button>
      </div>
      <form class="chat-compose" @submit.prevent="send(instruction)">
        <slot/>
        <textarea v-model="instruction" :disabled="blocked" :maxlength="limit" rows="2"
                  :aria-label="placeholder" :placeholder="placeholder" @keydown.enter="onEnter"></textarea>
        <button type="submit" class="button primary chat-send" aria-label="发送" :disabled="blocked || !instruction.trim()">
          <ArrowUp :size="16"/>
        </button>
      </form>
    </div>
  </aside>
</template>

<style scoped>
.slide-chat { min-width: 0; min-height: 0; display: flex; flex-direction: column; overflow: hidden; box-shadow: none; }
.chat-heading { display: flex; align-items: center; gap: 9px; padding: 13px 14px; border-bottom: 1px solid var(--line); }
.chat-heading h2 { font-size: 14px; flex: 1; }
.assistant-mark { color: var(--brand); display: grid; place-items: center; width: 29px; height: 29px; border-radius: 8px; background: #e9f3ed; }
.chat-flow { flex: 1; min-height: 0; overflow: auto; display: flex; flex-direction: column; gap: 13px; padding: 15px 14px; scrollbar-width: thin; }
.turn { align-self: flex-start; max-width: 96%; background: #f4f6f4; border-radius: 3px 13px 13px; padding: 9px 11px; font-size: 13px; line-height: 1.6; overflow-wrap: anywhere; }
.turn p { white-space: pre-wrap; }
.turn.user { align-self: flex-end; background: #e8f3eb; border-radius: 13px 3px 13px 13px; color: #214b38; }
.turn small { display: block; margin-top: 5px; color: var(--brand); font-size: 11px; }
.turn .turn-warning { color: #835330; }
.chat-empty, .pending { font-size: 13px; color: var(--sub); line-height: 1.6; }
.chat-bottom { display: grid; gap: 9px; padding: 11px; border-top: 1px solid var(--line); }
.suggestions { display: flex; flex-wrap: wrap; gap: 5px; }
.suggestions button { border-radius: 999px; border: 1px solid var(--line); background: #fbfcfb; padding: 5px 8px; font-size: 11px; text-align: left; color: var(--sub); }
.suggestions button:hover:enabled { background: var(--accent); color: var(--brand); }
.chat-compose { position: relative; display: grid; gap: 6px; padding: 8px; border: 1px solid #dce7df; border-radius: 12px; }
.chat-compose:focus-within { border-color: #86ae98; }
.chat-compose textarea { border: 0; resize: vertical; min-height: 48px; max-height: 160px; padding: 3px 34px 3px 3px; line-height: 1.5; font-size: 13px; color: var(--ink); background: transparent; }
.chat-compose textarea:focus { outline: 0; }
.chat-send { position: absolute; bottom: 7px; right: 7px; min-height: 29px; width: 29px; padding: 0; }
</style>
