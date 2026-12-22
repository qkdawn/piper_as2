<script setup>
import {ref,watch} from 'vue'
import MapAlignment from './MapAlignment.vue'
const degrees=ref('auto'),editing=ref(false)
const name=defineModel({type:String,required:true})
const props=defineProps({saved:Boolean,busy:Boolean,alignId:String})
watch(()=>props.alignId,()=>{degrees.value='auto';editing.value=false})
const emit=defineEmits(['save'])
function save(event){
  if(event.isComposing)return
  event.preventDefault()
  if(!props.busy&&!props.saved&&name.value.trim())emit('save',name.value.trim(),props.alignId?degrees.value:undefined)
}
</script>

<template>
  <div v-if="alignId&&!saved" class="orientation">
    <label><input type="checkbox" :checked="degrees==='auto'" :disabled="busy" @change="degrees=$event.target.checked?'auto':0"> 自动转正</label>
    <button type="button" :disabled="busy" @click="editing=true">{{ degrees==='auto'?'预览与调角':degrees+'° · 调角' }}</button>
    <MapAlignment v-if="editing" :id="alignId" :initial="degrees" @close="editing=false" @apply="degrees=$event;editing=false"/>
  </div>
  <div class="mapSaveRow">
    <label for="mapName">地图名称</label>
    <input id="mapName" v-model="name" maxlength="50" :readonly="saved" :disabled="busy" autocomplete="off"
           :title="name" placeholder="输入地图名称" @keydown.enter="save">
    <span v-if="saved" role="status">已保存</span>
    <button v-else id="mapSave" type="button" :disabled="busy||!name.trim()" @click="save">{{ busy?'保存中…':'保存地图' }}</button>
  </div>
</template>

<style scoped>
.orientation,.orientation label{display:flex;align-items:center;justify-content:space-between;gap:6px;font-size:13px}
.orientation button{background:none;border:0;color:var(--brand);font:inherit;cursor:pointer}
.orientation label input[type=checkbox]{width:auto;height:auto}
.mapSaveRow{
  display:grid;grid-template-columns:auto minmax(0,1fr) auto;gap:8px;align-items:center;
  font-size:13px;min-width:0;color:var(--muted);margin:10px 0
}
.mapSaveRow label[for=mapName]{margin:0;font-size:13px;white-space:nowrap}
.mapSaveRow #mapName{
  width:100%;min-width:0;height:32px;padding:0 8px;font:inherit;color:var(--ink);
  background:var(--field,#fff);border:1px solid var(--edge);border-radius:7px;text-overflow:ellipsis
}
.mapSaveRow #mapName[readonly]{padding:0;border-color:transparent;background:transparent}
.mapSaveRow #mapSave{padding:0 10px;height:32px;font:inherit;white-space:nowrap;background:var(--brand);color:white;border:0;border-radius:7px}
.mapSaveRow #mapSave:hover:enabled{background:#174aba}
.mapSaveRow #mapSave:disabled{opacity:.5}
.mapSaveRow [role=status]{color:var(--positive);white-space:nowrap}
</style>
