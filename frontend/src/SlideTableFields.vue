<script setup>
defineProps({ disabled:Boolean })
const table = defineModel({type:Object, required:true})

function changeHeader(index, value) {
  table.value = {...table.value, headers:table.value.headers.map((text, column) => column === index ? value : text)}
}
function changeCell(row, column, value) {
  const rows = table.value.rows.map((cells, index) => index === row ? cells.map((text, index) => index === column ? value : text) : cells)
  table.value = {...table.value, rows}
}
function resizeRows(add) {
  const rows = table.value.rows
  table.value = {...table.value, rows:add ? [...rows, table.value.headers.map(() => '')] : rows.slice(0, -1)}
}
function resizeColumns(add) {
  const resize = cells => add ? [...cells, ''] : cells.slice(0, -1)
  table.value = {headers:resize(table.value.headers), rows:table.value.rows.map(resize)}
}
</script>

<template>
  <fieldset class="table-fields" :disabled="disabled">
    <legend>实验记录表</legend>
    <div class="table-inputs" :style="{'--columns':table.headers.length}">
      <input v-for="(header, column) in table.headers" :key="'heading' + column" :value="header" maxlength="32"
             :aria-label="`表头第 ${column + 1} 列`" @input="changeHeader(column, $event.target.value)">
      <template v-for="(row, index) in table.rows" :key="index">
        <input v-for="(cell, column) in row" :key="column" :value="cell" maxlength="40"
               :aria-label="`第 ${index + 1} 行第 ${column + 1} 列`" @input="changeCell(index, column, $event.target.value)">
      </template>
    </div>
    <div class="toolbar table-actions">
      <button type="button" class="button small" :disabled="table.rows.length >= 4" @click="resizeRows(true)">加一行</button>
      <button type="button" class="button small" :disabled="!table.rows.length" @click="resizeRows(false)">删末行</button>
      <button type="button" class="button small" :disabled="table.headers.length >= 4" @click="resizeColumns(true)">加一列</button>
      <button type="button" class="button small" :disabled="table.headers.length <= 2" @click="resizeColumns(false)">删末列</button>
    </div>
  </fieldset>
</template>

<style scoped>
.table-fields { border:0; margin:0; padding:0; min-width:0; }
.table-fields legend { margin-bottom:6px; font-weight:600; font-size:13px; }
.table-inputs { display:grid; grid-template-columns:repeat(var(--columns), minmax(0,1fr)); gap:4px; }
.table-inputs input { width:100%; min-width:0; border:1px solid #dce6df; border-radius:5px; padding:5px; }
.table-actions { justify-content:flex-start; flex-wrap:wrap; margin-top:6px; }
</style>
