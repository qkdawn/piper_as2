<script setup>
import {computed,defineAsyncComponent,inject,onBeforeUnmount,ref,shallowRef,watch} from 'vue'
import {useRoute,useRouter} from 'vue-router'
import {useEventListener,useTimeoutFn} from '@vueuse/core'
import {sensorRequest,SvgIcon} from '../workspace.js'
import Library from '../sensors/Library.vue'
import ResourceDialog from '../sensors/ResourceDialog.vue'

const TaskDesk=defineAsyncComponent(()=>import('../sensors/TaskDesk.vue'))
const Playback=defineAsyncComponent(()=>import('../sensors/Playback.vue'))
const Mapping=defineAsyncComponent(()=>import('../sensors/Mapping.vue'))
const PatrolLibrary=defineAsyncComponent(()=>import('../sensors/PatrolLibrary.vue'))
const MapReview=defineAsyncComponent(()=>import('../sensors/MapReview.vue'))
const SimReview=defineAsyncComponent(()=>import('../sensors/SimReview.vue'))
const route=useRoute(),router=useRouter(),layout=inject('layout')
const requested=computed(()=>[route.query.replay].flat().find(Boolean))
const map=computed(()=>route.hash==='#map'||route.hash.startsWith('#map/'))
const library=computed(()=>route.hash==='#library'||route.hash==='#trash')
const patrol=computed(()=>/^#patrol(?:\/|$)/.test(route.hash))
const trash=computed(()=>route.hash==='#trash')
const review=computed(()=>!!requested.value&&!map.value&&!library.value&&!patrol.value)
const items=shallowRef([]),storage=shallowRef({}),error=ref(''),toast=ref(''),dialog=ref()
const available=computed(()=>items.value.filter(x=>!x.deleted))
const bags=computed(()=>available.value.filter(x=>x.type==='bag'))
const item=computed(()=>{
  if(!review.value)return
  const id=route.hash.startsWith('#view/')?route.hash.slice(6):requested.value
  return id==='latest'?bags.value.toSorted((a,b)=>b.created-a.created)[0]:available.value.find(x=>x.id===id)
})
const positions=new Map()
const show=hash=>router.push({query:route.query,hash})
const {start}=useTimeoutFn(()=>{toast.value=''},3600,{immediate:false})
function notify(message){
  toast.value=message
  start()
}
let sequence=0
async function refresh(){
  const token=++sequence
  if(!requested.value||map.value||patrol.value)return
  error.value=''
  try{
    const result=await sensorRequest('./resources')
    if(token!==sequence)return
    items.value=result.items
    storage.value=result.storage
    if(review.value&&!item.value){
      notify('没有可查看的资源')
      router.replace({query:route.query,hash:'#library'})
    }
  }catch(e){if(token===sequence)error.value=e.message}
}
watch([requested,map,library,patrol,()=>layout.tasksVersion],refresh,{immediate:true})
watch([item,trash,patrol],()=>{layout.detailTitle=patrol.value?'巡检管理':trash.value?'回收站':item.value?.name||''},{immediate:true})
onBeforeUnmount(()=>{sequence++;layout.detailTitle=''})
useEventListener(document,'keydown',event=>{
  if(event.key==='Escape'&&review.value&&!event.defaultPrevented&&!layout.immersive&&
    !event.target.closest('input,textarea,select')&&!document.querySelector('dialog[open]'))show('#library')
})
</script>

<template>
<TaskDesk v-if="!requested"/>
<template v-else>
  <Teleport to="#pageActions" defer>
    <div id="resourceHeader" v-if="!map&&!patrol">
      <button v-if="library" id="resourceImport" :class="trash?'warn':'dcPrimary'"
        @click="trash?dialog.open('purge',items.filter(x=>x.deleted)):dialog.open('import')">
        <SvgIcon v-if="!trash" name="upload"/>{{ trash?'清空回收站':'导入数据' }}
      </button>
      <button v-if="item" id="resourceExport" @click="dialog.open('export',[item])"><SvgIcon name="download"/>导出</button>
    </div>
  </Teleport>
  <Library :visible="library" :trash="trash" :items="items" :storage="storage" :error="error"
    @refresh="refresh" @show="show" @action="(op,rows)=>dialog.open(op,rows)" @notify="notify"/>
  <ResourceDialog ref="dialog" :storage="storage" @refresh="refresh" @notify="notify"/>
  <div id="dcToast" role="status" v-if="toast">{{ toast }}</div>
  <PatrolLibrary v-if="patrol" :hash="route.hash" @show="show" @notify="notify"/>
  <div id="walkPanel" v-else-if="map"><Mapping :hash="route.hash"/></div>
  <div id="recordingPanel" v-else-if="item?.type==='bag'||item?.mode==='grid'">
    <Playback :key="item.id" :item="item" :bags="bags" :positions="positions" @show="show"/>
  </div>
  <div v-else-if="item" :key="item.id" id="localReview">
    <MapReview v-if="item.type==='map'" :item="item" @show="show"/>
    <SimReview v-else :item="item" :positions="positions"/>
  </div>
  <p v-else-if="review&&error" role="alert">{{ error }}</p>
</template>
</template>
