<script setup>
import { computed } from 'vue'
import { Plus, X } from 'lucide-vue-next'

const props = defineProps({ role:String, classes:Array, legacyClasses:String })
const assignments = defineModel('assignments', {type:Array, required:true})
const homeroom = defineModel('homeroom', {type:String, required:true})
const grade = defineModel('grade', {type:String, required:true})
const instructor = computed(() => ['教师','班主任'].includes(props.role))
const grades = computed(() => [...new Set(props.classes.map(row => row.grade))])
</script>

<template>
  <div v-if="instructor || role === '级长'" class="wide scope-fields">
    <label v-if="role === '班主任'" class="field">
      <span>负责班级</span>
      <select v-model="homeroom" required>
        <option value="" disabled>请选择班级</option>
        <option v-for="row in classes" :key="row.id" :value="row.id">{{ row.className }}</option>
      </select>
    </label>
    <label v-if="role === '级长'" class="field">
      <span>负责年级</span>
      <select v-model="grade" required>
        <option value="" disabled>请选择年级</option>
        <option v-for="item in grades" :key="item">{{ item }}</option>
      </select>
    </label>
    <fieldset v-if="instructor" class="panel assignment-list">
      <legend>任课分配</legend>
      <p v-if="!assignments.length && role === '教师' && legacyClasses" class="muted">原班级名单 {{ legacyClasses }}，目前仅用于查阅学生。</p>
      <div v-for="(item,index) in assignments" :key="index" class="assignment-row">
        <label class="field"><span>任课班级</span>
          <select v-model="item.classId" required>
            <option value="" disabled>请选择班级</option>
            <option v-for="row in classes" :key="row.id" :value="row.id">{{ row.className }}</option>
          </select>
        </label>
        <label class="field"><span>任课科目</span><input v-model.trim="item.subject" required maxlength="80" placeholder="与考试科目名称一致"></label>
        <button type="button" class="icon-btn" :aria-label="'移除任课分配 ' + (index + 1)" @click="assignments.splice(index,1)"><X :size="16"/></button>
      </div>
      <button type="button" class="button small" :disabled="assignments.length >= 300" @click="assignments.push({classId:'',subject:''})"><Plus :size="16"/> 添加任课分配</button>
    </fieldset>
  </div>
</template>

<style scoped>
.scope-fields{display:grid;gap:12px}
.assignment-list{padding:12px;min-width:0;margin:0}
.assignment-list legend{font-size:13px;font-weight:600;padding:0 5px}
.assignment-list p{margin:0 0 8px}
.assignment-row{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1fr) auto;align-items:end;gap:8px;margin-bottom:10px}
</style>
