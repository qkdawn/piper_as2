<script setup>
const name=defineModel({type:String,required:true})
const props=defineProps({saved:Boolean,busy:Boolean})
const emit=defineEmits(['save'])
function save(event){
  if(event.isComposing)return
  event.preventDefault()
  if(!props.busy&&!props.saved&&name.value.trim())emit('save',name.value.trim())
}
</script>

<template>
  <div class="mapSaveRow">
    <label for="mapName">地图名称</label>
    <input id="mapName" v-model="name" maxlength="50" :readonly="saved" :disabled="busy" autocomplete="off"
           :title="name" placeholder="输入地图名称" @keydown.enter="save">
    <span v-if="saved" role="status">已保存</span>
    <button v-else id="mapSave" type="button" :disabled="busy||!name.trim()" @click="save">{{ busy?'保存中…':'保存地图' }}</button>
  </div>
</template>

<style scoped>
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
