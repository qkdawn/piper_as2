<script setup>
import {computed} from 'vue'
import {arena} from './scenes.js'

const props=defineProps({active:String,items:Array})
const emit=defineEmits(['pick'])
const current=computed(()=>props.items.find(s=>s.id===props.active))
const value=id=>id===arena.id?'lab':id
function change(event){
  const select=event.target
  const id=select.value
  select.value=value(props.active)
  if(id)emit('pick',id==='lab'?arena.id:id,props.items.find(s=>value(s.id)===id)?.name)
}
</script>

<template>
  <div class="sceneChoice" :title="current?.name">
    <svg aria-hidden="true" viewBox="0 0 24 24"><path d="m3 5 6-3 6 3 6-3v17l-6 3-6-3-6 3ZM9 2v17m6-14v17"/></svg>
    <span>场景</span>
    <select aria-label="导航场景" :value="value(active)" @change="change">
      <option v-for="s in items" :key="s.id" :value="value(s.id)">{{ s.name }}</option>
      <option v-if="!current" disabled :value="active">{{active}}</option>
    </select>
  </div>
</template>

<style scoped>
.sceneChoice svg{width:16px;height:16px;fill:none;stroke:currentColor;stroke-linejoin:round;stroke-width:1.65}
.sceneChoice select:enabled:hover{background:#eef4fc;color:var(--brand)}
</style>
