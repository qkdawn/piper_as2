<script setup>
import {computed,inject,onBeforeUnmount,onMounted,shallowRef} from 'vue'
import {arena,sceneCatalog} from '../services/scenes.js'

const props=defineProps({active:String,locked:String,site:Boolean,navigation:Boolean,items:Array})
const emit=defineEmits(['pick'])
const local=inject('config',{}).entry!=='sensors'
const localScenes=shallowRef([arena])
const scenes=computed(()=>props.items||localScenes.value)
const current=computed(()=>scenes.value.find(s=>s.id===props.active))
const controller=new AbortController()
const value=id=>id===arena.id?'lab':id
onMounted(async()=>{
  if(!local||!props.site)return
  const {signal}=controller
  try{
    localScenes.value=await sceneCatalog(signal)
  }catch{ /* The indoor option still opens the dashboard. */ }
})
onBeforeUnmount(()=>controller.abort())
function change(event){
  const select=event.target
  const id=select.value
  select.value=props.site?'site':value(props.active)
  emit('pick',id==='lab'?arena.id:id)
}
</script>

<template>
  <div class="sceneChoice" :title="locked||(site?'现场栅格':current?.name)">
    <svg aria-hidden="true" viewBox="0 0 24 24"><path d="m3 5 6-3 6 3 6-3v17l-6 3-6-3-6 3ZM9 2v17m6-14v17"/></svg>
    <select aria-label="导航场景" :disabled="!!locked" :value="site?'site':value(active)" @change="change">
      <option v-for="s in scenes" :key="s.id" :value="value(s.id)">{{ s.name }}</option>
      <option v-if="!site&&!current" disabled :value="active">{{active}}</option>
      <option v-if="site" value="site">现场栅格</option>
      <option v-else-if="navigation" value="choose">选择现场地图…</option>
    </select>
  </div>
</template>

<style scoped>
.sceneChoice svg{width:16px;height:16px;fill:none;stroke:currentColor;stroke-linejoin:round;stroke-width:1.65}
.sceneChoice select:enabled:hover{background:#eef4fc;color:#245ace}
.sceneChoice select:disabled{color:inherit;opacity:1;cursor:default}
</style>
