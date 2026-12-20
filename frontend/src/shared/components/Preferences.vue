<script setup>
import {inject, ref, watch} from 'vue'
import {sensorRequest, SvgIcon} from '../../app/workspace.js'

const props = defineProps({fold:Boolean})
const emit = defineEmits(['save','busy'])
const layout = inject('layout')
const path = ref('')
const message = ref('')
const error = ref(false)
const pending = ref('')
// TaskStatus may finish its first request after this dialog has opened.
watch(()=>layout.storage,(current,previous)=>{
  if(previous===undefined||path.value===previous)path.value=current
},{immediate:true})

async function storage(op) {
  if(pending.value)return
  pending.value=op
  emit('busy',true)
  message.value=''
  error.value=false
  try {
    const directory=path.value.trim()
    await sensorRequest('/api/archive', {op,path:directory})
    if(op==='configure')layout.storage=path.value=directory
    message.value=op==='configure'?'存储目录已更新':'索引与导出缓存已清理'
    layout.tasksVersion++
  } catch (e) {
    error.value=true
    message.value=e.name==='TimeoutError'?'请求超时，请重新打开设置核对目录':e.message
  } finally {
    pending.value=''
    emit('busy',false)
  }
}
</script>

<template>
  <fieldset>
    <legend><SvgIcon name="fold"/>工作区</legend>
    <label class="preference-row">默认折叠导航栏
      <input type="checkbox" :checked="fold" @change="emit('save','fold',$event.target.checked)">
    </label>
    <label class="preference-row">隐藏最近工作
      <input type="checkbox" :checked="layout.hideRecent" @change="emit('save','hideRecent',$event.target.checked)">
    </label>
  </fieldset>
  <fieldset :disabled="!!pending">
    <legend><SvgIcon name="data"/>数据与存储</legend>
    <form class="storage-setting" @submit.prevent="storage('configure')">
      <label for="storagePath">新资源存储目录</label>
      <input id="storagePath" class="ws-field" v-model="path" placeholder="输入本机绝对路径" :title="path"
             spellcheck="false" @input="message=''">
      <button class="ws-action primary" :disabled="!path.trim()||path.trim()===layout.storage">
        {{ pending==='configure'?'保存中…':'保存目录' }}
      </button>
    </form>
    <div class="preference-row">
      <div>索引与导出缓存<small>清理后保留录包、地图和巡检记录</small></div>
      <button type="button" class="ws-action" @click="storage('clear')">{{ pending==='clear'?'清理中…':'清理缓存' }}</button>
    </div>
    <output :class="{failed:error}">{{ message }}</output>
  </fieldset>
</template>

<style scoped>
fieldset{min-width:0;margin:0;padding:0;border:none}
fieldset+fieldset{margin-top:12px;border-top:1px solid var(--edge);padding-top:16px}
legend{display:flex;align-items:center;gap:8px;float:left;width:100%;padding:0;margin-bottom:6px;font-size:15px;font-weight:600}
legend svg{color:var(--muted)}
.preference-row{clear:both;display:flex;align-items:center;justify-content:space-between;gap:12px;padding:9px 0;font-size:14px;font-weight:400;color:var(--ink)}
.preference-row input{cursor:pointer;accent-color:var(--brand);width:17px;height:17px;margin:0 2px}
.storage-setting{display:grid;grid-template-columns:minmax(0,1fr) auto;align-items:stretch;gap:6px 8px;clear:both;padding:8px 0;margin:0}
.storage-setting label{grid-column:1/-1;font-size:13px;color:var(--muted);font-weight:500}
.storage-setting input{cursor:text}
small{display:block;font-size:12px;color:var(--muted);margin-top:3px}
output:not(:empty){display:block;margin-top:8px;color:var(--positive);font-size:13px;overflow-wrap:anywhere}
output.failed{color:var(--danger)}
</style>
