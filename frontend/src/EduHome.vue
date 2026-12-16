<script setup>
import { onMounted, ref } from 'vue'
import { ArrowUpRight, CalendarDays, GraduationCap, Repeat2, Sparkles, Users } from 'lucide-vue-next'
import { api, notify, user } from './client'

const emit = defineEmits(['navigate'])
const data = ref({})
const cards = [
  {id:'students',label:'在读学生',icon:Users,color:'green',status:'在读'},
  {id:'grades',label:'成绩记录',icon:GraduationCap,color:'blue'},
  {id:'timetable',label:'排课规则',icon:CalendarDays,color:'sand'},
  {id:'swaps',label:'待审核换课',icon:Repeat2,color:'purple',status:'待审核'},
]
onMounted(async () => {
  try { data.value = await api('/records/home') }
  catch (error) { notify(error.message) }
})
</script>

<template>
  <section class="page-content">
    <div class="page-heading"><div><div class="eyebrow">教务工作区</div><h1>{{ user.name }}，你好</h1><p>查看教务数据和待处理事项，或进入常用工作。</p></div><button class="button primary" @click="emit('navigate','comment')"><Sparkles :size="17"/> 生成学生评语</button></div>
    <div class="stat-grid">
      <button v-for="card in cards" :key="card.id" class="panel stat" @click="emit('navigate',card.id,{status:card.status})">
        <span class="shortcut-icon" :class="card.color"><component :is="card.icon" :size="21"/></span>
        <ArrowUpRight class="shortcut-arrow" :size="18"/><strong>{{ data[card.id] ?? '—' }}</strong><span>{{ card.label }}</span>
      </button>
    </div>
    <div class="edu-home-bottom">
      <div class="panel info-panel"><div class="panel-heading"><h2>常用入口</h2></div>
        <button class="draft-list" @click="emit('navigate','students')"><Users :size="18"/> 维护学生档案 <ArrowUpRight :size="16"/></button>
        <button class="draft-list" @click="emit('navigate','timetable')"><CalendarDays :size="18"/> 查看班级课表 <ArrowUpRight :size="16"/></button>
        <button class="draft-list" @click="emit('navigate','corrections',user.role === '管理员' ? {status:'待审核'} : {})"><GraduationCap :size="18"/> {{ user.role === '管理员' ? '待审核成绩更正' : '查看成绩更正' }} <ArrowUpRight :size="16"/></button>
      </div>
      <div class="panel edu-callout"><span class="shortcut-icon green"><Sparkles :size="22"/></span><h2>智能对话</h2><p>在同一个对话里查询学生成绩和课表，或生成学情报告。</p><button class="button" @click="emit('navigate','chat')">打开智能对话 <ArrowUpRight :size="16"/></button></div>
    </div>
  </section>
</template>
