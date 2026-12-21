<script setup>
import {computed,inject,ref,shallowRef,onMounted,onBeforeUnmount,watch} from 'vue'
import {useRtc} from '../../communication/rtc'
import {sensorRequest} from '../../app/workspace.js'
import {patrolGrid} from '../../app/workspaceRoutes.js'
import {startPatrol} from '../patrol/livePatrol.js'
import ResizeGrip from '../map/ResizeGrip.vue'
import NavigationPanel from '../patrol/NavigationPanel.vue'
import NavigationActions from './NavigationActions.vue'
import NavigationExecution from './NavigationExecution.js'
import OnboardInspection from './OnboardInspection.vue'
import RobotLocalization from './RobotLocalization.js'
import MotionDiagnostics from './MotionDiagnostics.vue'
import NavigationMapPicker from '../map/NavigationMapPicker.vue'
import PatrolMap from '../map/PatrolMap.vue'
const rtc=useRtc()
const selected=ref(-1)
function editStation(index,patch){
 if(locked.value||busy.value||!points.value[index])return
 Object.assign(points.value[index],patch)
 selected.value=index
}
const patrolMap=ref(null),inspection=ref(null)
function connect(){document.getElementById('device-link')?.click()}
const bench=inject('bench')
const maps=shallowRef([]),mapId=ref(''),grid=shallowRef(null)
const state=shallowRef({available:false,phase:'offline'}),error=ref(''),busy=ref(false),multi=ref([]),single=ref([]),returnHome=ref(true)
const requested=new URLSearchParams(bench.navigationQuery)
const loops=ref(1),patrol=ref(!requested.has('patrolPoint'))
const binding=computed(()=>{
 const g=grid.value,id=mapId.value
 if(!id||!g||(g.mapFrame??g.frame??'map')!=='map'||!/^[a-f0-9]{64}$/.test(g.version))return null
 return {kind:'grid',id,version:g.version,frame:'map',name:maps.value.find(m=>m.id===id)?.name||id}
})
const points=computed({
 get:()=>patrol.value?multi.value:single.value,
 set:value=>{if(patrol.value)multi.value=value;else single.value=value}
})
const places=computed(()=>points.value.map(p=>({...p,yaw:p.yaw===''?null:p.yaw})))
const waypoints=computed(()=>places.value.map(p=>[p.x,p.y,p.yaw]))
function applyPlaces(selection){
 if(locked.value||busy.value)return
 patrol.value=selection.patrol
 points.value=selection.points.map(p=>({...p}))
 if(selection.patrol)loops.value=selection.loops
 selected.value=points.value.length-1
}
function addPoint(x,y,yaw=null){
 if(locked.value||busy.value)return
 if(patrol.value)points.value.push({x,y,yaw})
 else points.value.splice(0,1,{x,y,yaw})
 selected.value=points.value.length-1
}
const active=computed(()=>['running','starting','canceling','returning'].includes(state.value.phase))
const loading=computed(()=>['uploading','loading','localizing'].includes(state.value.phase))
const resumable=computed(()=>['paused','failed'].includes(state.value.phase))
const taskPresent=computed(()=>(active.value||resumable.value)&&Array.isArray(state.value.waypoints)&&state.value.waypoints.length>0)
const locked=computed(()=>active.value||taskPresent.value)
const current=computed(()=>{
 const s=state.value
 if(s.mapId!==mapId.value||(s.mapFrame??s.frame??'map')!=='map')return null
 if(s.mapVersion&&s.mapVersion!==binding.value?.version)return null
 return s
})
const ready=computed(()=>!busy.value&&!active.value&&!loading.value&&current.value?.available)
const labels={uploading:'正在传输地图',loading:'正在加载地图',localizing:'正在自动定位',idle:'待巡检',failed:'未完成',stopped:'已停止',offline:'机载导航未连接',ready:'待命',running:'巡检中',starting:'正在启动',paused:'已暂停',arrived:'已完成',blocked:'未完成',error:'运行异常',canceled:'已停止',returning:'返航中',canceling:'正在停车'}
const path=computed(()=>current.value?.path||[])
const pose=computed(()=>current.value?.pose)
let timer,disposed=false,polling=false,sequence=0
async function refresh(follow=false){
 if(disposed||polling)return
 polling=true
 const ticket=sequence
 try{
  const after=follow?'?after='+encodeURIComponent(state.value.completeViewId||''):''
  const next=await sensorRequest('/api/navigation/state'+after,undefined,5000)
  if(ticket!==sequence)return
  const prev=state.value
  // A pulled cloud can arrive between two reports. Reuse the unchanged grid and pose.
  if(next.cloudPull&&next.viewId&&next.viewId===prev.viewId&&next.epoch===prev.epoch&&
     next.mapId===prev.mapId&&next.pose&&prev.pose&&next.localView&&prev.localView){
   next.pose=prev.pose
   next.path=prev.path
   for(const name of ['grid','cylinders','trajectory'])next.localView[name]=prev.localView[name]
  }
  state.value=next
 }catch(e){if(ticket===sequence)state.value={available:false,phase:'offline',note:e.message}}finally{polling=false}
}
const listing=ref(true)
const choosing=computed(()=>!mapId.value&&!locked.value&&!loading.value&&!busy.value)
async function mapList(){
 listing.value=true
 error.value=''
 try{
  const list=await sensorRequest('/sensors/maps/list')
  maps.value=list.filter(patrolGrid)
  const id=requested.get('mapId')
  if(disposed||mapId.value)return
  if(id&&!maps.value.some(m=>m.id===id)){
   error.value='所选地图不可用，请重新选择。'
   return
  }
  mapId.value=id||(state.value.connected&&maps.value.find(m=>m.id===state.value.mapId)?.id)||''
 }catch(e){error.value=e.message}finally{listing.value=false}
}
watch(mapId,async (id,_,onCleanup)=>{
 let stale=false
 onCleanup(()=>{stale=true})
 selected.value=-1;multi.value=[];single.value=[];loops.value=1;grid.value=null;error.value=''
 if(!id)return
 try{
  const item=await sensorRequest('/sensors/maps/grid?id='+encodeURIComponent(id))
  if(stale)return
  grid.value=item
 }catch(e){if(!stale)error.value=e.message}
})
watch(()=>[state.value.epoch,state.value.mapId,taskPresent.value],()=>{if(taskPresent.value&&state.value.mapId)mapId.value=state.value.mapId})

async function send(op){
 if(disposed||busy.value)return
 if(op==='load_map'&&(locked.value||!mapId.value||mapId.value==='walk'))return
 busy.value=true;error.value=''
 try{
  let body={op}
  if(op==='return'||op==='load_map'||op==='relocalize')body.mapId=mapId.value
  if(op==='start')body=startPatrol(mapId.value,waypoints.value,patrol.value?loops.value:1,{returnHome:returnHome.value,pose:pose.value})
  const reply=await sensorRequest('/api/navigation/control',{...body,tab:rtc.tab})
  if(disposed)return
  if(op!=='load_map'&&reply.error)throw Error(reply.error)
  sequence++
  state.value=reply
  await refresh()
 }catch(e){error.value=e.message}finally{busy.value=false}
}
async function poll(){
 if(disposed)return
 const follow=state.value.connected&&typeof state.value.completeViewId==='string'&&!document.hidden
 await refresh(follow)
 if(!disposed)timer=setTimeout(poll,follow&&!polling&&!busy.value&&state.value.viewId?0:500)
}
onMounted(async()=>{await refresh();if(!disposed)await mapList();if(!disposed)timer=setTimeout(poll,500)})
onBeforeUnmount(()=>{disposed=true;sequence++;clearTimeout(timer)})
</script>

<template>
 <section class="live-navigation navigationBoard" :class="{picking:choosing&&!state.connected}" aria-label="真机导航巡检">
  <NavigationMapPicker v-if="choosing" :maps="maps" :pending="listing" :error="error" :collect="bench.links.collect"
    @select="mapId=$event" @retry="mapList" @saved="maps=[$event,...maps];mapId=$event.id"/>
  <div v-else class="map-view">
   <div class="map-bar">
  <button v-if="mapId&&!locked" :disabled="busy||loading" @click="mapId=''">地图列表</button>
  <label><select v-model="mapId" :disabled="locked||busy" aria-label="巡检地图"><option disabled value="">选择地图</option><option v-for="m in maps" :key="m.id" :value="m.id">{{m.name||m.id}}</option></select></label>
  <span v-if="grid&&(!state.connected||!current)" class="preview-tag">本地预览</span>
  <button v-if="state.connected&&current" :disabled="busy||locked||loading||!grid||!mapId||mapId==='walk'||!state.connected" @click="send('load_map')">加载地图并定位</button>
  <button v-if="state.connected" :disabled="busy||locked||loading||!current||!state.connected||state.cancelling"
    title="保留当前地图和里程计，重新搜索全图并清除旧返航点" @click="send('relocalize')">全局重定位</button>
    <div id="plannerLayout" class="viewTools"></div>
   </div>
   <PatrolMap ref="patrolMap" v-if="grid" :grid="grid" :state="current" :pose="pose" :path="path" :locked="locked||busy"
     :route="waypoints" :task="taskPresent?current:null" @pick="addPoint"  :selected="selected"
     @select="selected=$event" @edit="editStation"/>
   <div v-else class="empty">
    <a v-if="!maps.length" :href="bench.links.collect">前往采集建图</a>
    <span v-else>{{error|| (mapId?'正在加载地图…':'请选择巡检地图')}}</span>
   </div>
  <div v-if="mapId" class="telemetry" aria-label="机载状态">
    <RobotLocalization :state="state" :map-id="mapId"/>
    <span v-if="pose" class="position">{{pose.slice(0,2).map(x=>x.toFixed(2)).join(', ')+' m · '+Math.round(pose[2]*180/Math.PI)+'°'}}</span>
    <span v-if="path.length" class="path">路径 {{path.length}} 点</span>
  </div>
  </div>
  <template v-if="!choosing||state.connected">
  <ResizeGrip/>
  <NavigationPanel onboard v-model:selected="selected" :unavailable="!mapId" :binding="binding" :points="places" :patrol="patrol"
                   v-model:loops="loops" :locked="busy||locked" :executing="locked"
                   @orient="patrolMap?.orient()" @mode="patrol=$event;selected=points.length-1" @apply="applyPlaces" @change="points=$event"
                   @edit="(i,key,value)=>points[i][key]=value">
   <template #more><button @click="inspection.showModal()">机载诊断</button></template>
   <template #status><span v-if="state.connected||locked" class="phase" :class="{connected:state.connected}">{{labels[state.phase]||state.phase}}</span></template>
   <template #empty>尚未选择地图</template>
   <template #editor>
    <p v-if="mapId==='walk'" class="note">请选择导航地图</p>
    <span v-if="places.some(p=>p.action&&p.action!=='arrive')" class="note" role="status">真机不执行停留和快照动作</span>
   </template>
   <template #details>
    <label v-if="!locked&&mapId" class="return">结束后返回起点<input v-model="returnHome" type="checkbox" role="switch" :disabled="busy"></label>
    <NavigationExecution v-if="current" :state="current"/>
    <MotionDiagnostics v-if="locked" :state="state"/>
    <dialog ref="inspection" class="inspectDialog" @click.self="inspection.close()">
      <div>
        <button class="closeInspection" aria-label="关闭诊断" @click="inspection.close()">×</button>
        <OnboardInspection :active-id="state.mapId" :maps="maps" :locked="locked||busy||loading" @select="mapId=$event;inspection.close()"/>
        <MotionDiagnostics v-if="!locked&&(state.connected||state.motion||state.lastMotion)" :state="state"/>
      </div>
    </dialog>
   </template>
   <template #actions>
    <p v-if="state.note&&(state.connected||state.note!=='请先连接 AS2')" class="note" role="status">{{state.note}}</p>
  <p v-if="state.pending && state.pending!==state.ack" role="status" class="note">等待机载确认</p>
  <p v-if="error" role="alert">{{error}}</p>
    <NavigationActions v-if="!locked&&!state.connected" label="连接 AS2" :disabled="busy" @submit="connect"/>
    <NavigationActions v-else-if="!locked&&!current" :label="loading?labels[state.phase]:'加载地图并定位'"
      :disabled="busy||loading||!grid||!mapId||mapId==='walk'" stop-label="停止" :stop-disabled="busy" @submit="send('load_map')" @stop="send('stop')"/>
    <NavigationActions v-else :label="active?'暂停':taskPresent?'继续':patrol?'开始巡检':'开始导航'" :pausing="active"
      :disabled="active?busy:taskPresent?busy||state.cancelling||!state.available:!ready||!points.length"
      stop-label="停止" :stop-disabled="busy||!state.connected"
      @submit="send(active?'pause':taskPresent?'resume':'start')" @stop="send('stop')">
      <button :disabled="!ready||state.cancelling||state.home===null" @click="send('return')">返航</button>
    </NavigationActions>
   </template>
  </NavigationPanel>
  </template>
 </section>
</template>
<style scoped>
.live-navigation{height:calc(100dvh - var(--bench-top));margin:calc(-1 * var(--pad));background:white;font-size:13px}
.map-view{display:grid;min-height:0;min-width:0;container-type:inline-size}
.map-view{grid-template-rows:auto minmax(0,1fr) auto}
.map-bar,.map-bar label,.return,.telemetry{display:flex;align-items:center;gap:9px}
.map-bar{padding:10px 14px;border-bottom:1px solid var(--edge);flex-wrap:wrap}
.map-bar label{min-width:0;flex:1 1 112px;font-weight:600}
.map-bar select{width:0;min-width:0;flex:1;max-width:360px;text-overflow:ellipsis}
.map-bar :is(button,select){
 border:1px solid #d4deeb;border-radius:7px;padding:0 10px;height:32px;font:inherit;background:white;color:#243854;font-size:13px
}
.inspectDialog{padding:0;border:0;border-radius:12px;background:var(--panel,#fff);color:inherit;width:min(460px,90vw)}
.inspectDialog::backdrop{background:#12264347}
.inspectDialog>div{padding:22px}
.closeInspection{float:right;border:0;background:none;font-size:18px;color:var(--muted)}
.return{justify-content:space-between;cursor:pointer}
.return input{appearance:none;margin:0;width:34px;height:20px;padding:3px;background:#c7d2e1;border:0;border-radius:12px;cursor:pointer}
.return input:checked{background:var(--brand)}
.return input:before{content:"";display:block;background:white;border-radius:50%;width:14px;height:14px;transition:transform .16s}
.return input:checked:before{transform:translateX(14px)}
#plannerLayout:empty{display:none}
@container (max-width:500px){
 .map-bar{gap:6px;padding:8px}
 .map-bar :is(button,select){padding-inline:7px}
 .preview-tag{font-size:12px}
}
.map-bar button:enabled{color:var(--brand)}
.live-navigation button:disabled{opacity:.55;cursor:default}
.live-navigation button:enabled:hover{border-color:var(--brand);background:#edf4ff}
.empty{display:grid;place-items:center;background:#f1f5fa}
.telemetry :deep(.robotLocation){min-width:0;overflow-wrap:anywhere}
.telemetry :deep(summary){cursor:pointer;color:#53657c}
.telemetry :deep(details[open] div){display:flex;gap:4px 14px;flex-wrap:wrap;padding-top:5px}
.telemetry :deep(.robotLocation b){color:#183755}
.telemetry :deep(.robotLocation .tracking){color:#087956}
.telemetry :deep(.robotLocation em){font-style:normal;overflow-wrap:anywhere}
.telemetry{gap:6px 18px;padding:9px 14px;color:#53657c;font-size:12px;flex-wrap:wrap;border-top:1px solid var(--edge)}
.phase:before{content:"";display:inline-block;width:7px;height:7px;border-radius:50%;background:#96a5b8;margin-right:6px}
.path{color:#2869b9}
.phase.connected:before{background:#15956d}
@media(max-width:820px){
 .live-navigation{height:auto;grid-template-rows:55dvh auto}
}
.note,[role=alert]{font-size:12px;color:#607087;margin:4px 0}
[role=alert]{color:#ae2831}
.live-navigation.picking{grid-template-columns:1fr;grid-template-rows:minmax(0,1fr);height:calc(100dvh - var(--bench-top))}
.preview-tag{font-size:12px;color:#53657c}
</style>
