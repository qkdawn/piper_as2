<script setup>
import Button from '../../shared/ui/Button.vue'
import Badge from '../../shared/ui/Badge.vue'
import Switch from '../../shared/ui/Switch.vue'
import {ArrowLeft,LocateFixed,Map as MapIcon,MapPinned,CornerUpLeft,House,Activity,Radio,ChevronDown,Settings2} from '@lucide/vue'
import LoadingHint from '../../shared/components/LoadingHint.vue'
import {computed,inject,ref,shallowRef,onMounted,onBeforeUnmount,watch} from 'vue'
import {useRtc} from '../../communication/rtc'
import {sensorRequest} from '../../app/workspace.js'
import {patrolGrid} from '../../app/workspaceRoutes.js'
import {startPatrol} from '../patrol/livePatrol.js'
import ResizeGrip from '../map/ResizeGrip.vue'
import NavigationPanel from '../patrol/NavigationPanel.vue'
import NavigationActions from './NavigationActions.vue'
import NavigationExecution from './NavigationExecution.js'
import LiveExecution from './LiveExecution.vue'
import OnboardInspection from './OnboardInspection.vue'
import RobotLocalization,{mapObservation} from './RobotLocalization.js'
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
const diagnosticsOpen=ref(false)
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
const task=computed(()=>{
 const s=state.value
 return s.task?{...s,...s.task,waypoints:s.task.waypoints??s.waypoints}:s
})
const active=computed(()=>['running','starting','canceling','returning'].includes(task.value.phase))
const loading=computed(()=>['uploading','loading','localizing','recovering'].includes(state.value.phase))
const taskPresent=computed(()=>(active.value||['paused','failed','interrupted'].includes(task.value.phase))&&task.value.waypoints?.length>0)
const locked=computed(()=>active.value||taskPresent.value)
const current=computed(()=>mapObservation(state.value,mapId.value,binding.value?.version))
const onboardMap=computed(()=>state.value.desiredMap?.id||state.value.mapId)
const fresh=computed(()=>state.value.connected&&!state.value.stale&&!(state.value.age>=2)&&state.value.phase!=='offline')
const drive=computed(()=>{
 const {drive,age}=state.value
 return fresh.value&&drive&&drive.age+(age??0)<=2?drive:null
})
const retry=computed(()=>fresh.value&&state.value.desiredMap?.id&&
  state.value.runtime?.phase==='error'&&mapId.value===onboardMap.value&&!active.value)
const pending=computed(()=>state.value.pending&&state.value.pending!==state.value.ack)
const ready=computed(()=>!busy.value&&!pending.value&&!active.value&&!loading.value&&current.value?.available)
const serviceLabels={ready:'导航可用',recovering:'正在恢复导航',localizing:'导航准备中',error:'导航异常',loading:'正在加载',stopping:'正在卸载',idle:'导航未启用'}
const componentLabels={ready:'就绪',running:'运行中',waiting:'等待依赖',error:'异常',recovering:'恢复中',stopping:'停止中',starting:'启动中'}
const labels={uploading:'正在传输地图',loading:'正在加载地图',localizing:'正在自动定位',idle:'待巡检',failed:'未完成',stopped:'任务已终止',offline:'机载导航未连接',ready:'待命',running:'巡检中',starting:'正在启动',paused:'任务已暂停',arrived:'已完成',blocked:'未完成',error:'运行异常',canceled:'任务已取消',returning:'返航中',canceling:'正在取消目标'}
const stopCode=computed(()=>drive.value?.stopMatched?drive.value.stopResponse:null)
const stopFailed=computed(()=>stopCode.value!=null&&stopCode.value!==0)
const stopStatus=computed(()=>{
 if(!fresh.value||!state.value.stopRequested)return ''
 if(!drive.value?.stopMatched)return '尚未确认发出'
 if(stopCode.value==null)return '已发出，等待设备回应'
 return stopCode.value===0?'设备已接受':'设备返回错误 '+stopCode.value
})
const driveError=computed(()=>{
 const message=drive.value?.error
 return stopStatus.value&&message==='StopMove response '+stopCode.value?'':message
})
// Body telemetry has its own clock. Expire it even if the next poll stalls.
const bodyExpired=ref(false)
watch(state,({bodyVelocity},_,onCleanup)=>{
 const age=bodyVelocity?.age
 bodyExpired.value=!Number.isFinite(age)||age<0||age>=2
 if(bodyExpired.value)return
 const expiry=setTimeout(()=>{bodyExpired.value=true},(2-age)*1000)
 onCleanup(()=>clearTimeout(expiry))
})
const bodySpeed=computed(()=>{
 const v=state.value.bodyVelocity?.v
 if(bodyExpired.value||!Number.isFinite(v?.[0])||!Number.isFinite(v?.[1]))return null
 return {linear:Math.hypot(v[0],v[1]).toFixed(3),yaw:Number.isFinite(v[2])?v[2].toFixed(3):'—'}
})
const path=computed(()=>current.value?.path||[])
const pose=computed(()=>current.value?.pose)
const phaseLabel=computed(()=>{
 if(!fresh.value)return state.value.connected?'等待机载状态':'未连接'
 if(state.value.cancelling&&['paused','stopped'].includes(task.value.phase))
  return task.value.cancelResult==='accepted'?'等待 Nav2 结束目标':'正在取消目标'
 const phase=locked.value?task.value.phase:state.value.phase
 return phase==='interrupted'?'任务中断':labels[phase]||serviceLabels[phase]||phase
})
function update(next){
 // Preserve only read-only progress when the bridge is unreachable.
 if((!next.connected||next.phase==='offline')&&locked.value){
  const {phase,mapId,waypoints,completed,total,loops,returnHome,auto_yaw}=task.value
  next.task={phase,mapId,waypoints,completed,total,loops,returnHome,auto_yaw}
 }
 state.value=next
}
let timer,disposed=false,polling=false,sequence=0,command=0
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
     next.runtimeId===prev.runtimeId&&next.mapId===prev.mapId&&next.pose&&prev.pose&&next.localView&&prev.localView){
   next.pose=prev.pose
   next.path=prev.path
   for(const name of ['grid','cylinders','trajectory'])next.localView[name]=prev.localView[name]
  }
  update(next)
 }catch(e){if(ticket===sequence)update({available:false,phase:'offline',note:e.message})}finally{polling=false}
}
const listing=ref(true)
const choosing=computed(()=>!mapId.value&&!locked.value&&!loading.value&&!busy.value)
async function mapList(initialState){
 listing.value=true
 error.value=''
 try{
  const [list]=await Promise.all([sensorRequest('/sensors/maps/list'),initialState])
  if(disposed)return
  maps.value=list.filter(patrolGrid)
  const id=requested.get('mapId')
  if(disposed||mapId.value)return
  if(id&&!maps.value.some(m=>m.id===id)){
   error.value='所选地图不可用，请重新选择。'
   return
  }
  mapId.value=id||(state.value.connected&&maps.value.find(m=>m.id===onboardMap.value)?.id)||''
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
watch([()=>state.value.epoch,onboardMap,()=>task.value.mapId,taskPresent],()=>{
 if(taskPresent.value&&task.value.mapId)mapId.value=task.value.mapId
 else if(!mapId.value&&onboardMap.value&&maps.value.some(m=>m.id===onboardMap.value))mapId.value=onboardMap.value
})

async function send(op){
 if(disposed||busy.value&&op!=='stop')return
 if(op==='load_map'&&(locked.value||!mapId.value||mapId.value==='walk'))return
 const ticket=++command
 busy.value=true;error.value=''
 try{
  let body={op}
  if(['return','load_map','relocalize','retry_navigation','unload_map'].includes(op))body.mapId=mapId.value
  if(op==='start')body=startPatrol(mapId.value,waypoints.value,patrol.value?loops.value:1,{returnHome:returnHome.value,pose:pose.value})
  const reply=await sensorRequest('/api/navigation/control',{...body,tab:rtc.tab})
  if(disposed||ticket!==command)return
  if(op!=='load_map'&&reply.error&&(!reply.pending||reply.pending===reply.ack))throw Error(reply.error)
  sequence++
  update(reply)
  await refresh()
 }catch(e){if(ticket===command)error.value=e.message}finally{if(ticket===command)busy.value=false}
}
async function poll(){
 if(disposed)return
 const follow=state.value.connected&&typeof state.value.completeViewId==='string'&&!document.hidden
 await refresh(follow)
 if(!disposed)timer=setTimeout(poll,follow&&!polling&&!busy.value&&state.value.viewId?0:500)
}
onMounted(async()=>{
 await mapList(refresh())
 if(!disposed)timer=setTimeout(poll,500)
})
onBeforeUnmount(()=>{disposed=true;sequence++;clearTimeout(timer)})
</script>

<template>
 <section class="live-navigation navigationBoard" :class="{picking:choosing&&!state.connected}" aria-label="真机导航巡检">
  <LoadingHint v-if="listing&&choosing&&(requested.get('mapId')||rtc.connected)">
   <span class="empty" role="status">正在加载地图…</span>
  </LoadingHint>
  <NavigationMapPicker v-else-if="choosing" :maps="maps" :pending="listing" :error="error" :collect="bench.links.collect"
    @select="mapId=$event" @retry="mapList()" @saved="maps=[$event,...maps];mapId=$event.id"/>
  <div v-else class="map-view">
   <div class="map-bar">
  <Button size="icon-sm" variant="ghost" v-if="mapId&&!locked" title="地图列表" aria-label="地图列表" :disabled="busy||loading" @click="mapId=''"><ArrowLeft/></Button>
  <label class="map-select"><MapIcon/><select v-model="mapId" :disabled="locked||busy" aria-label="巡检地图"><option disabled value="">选择地图</option><option v-for="m in maps" :key="m.id" :value="m.id">{{m.name||m.id}}</option></select><ChevronDown/></label>
  <Badge v-if="grid&&(!state.connected||!current)" class="preview-tag">本地预览</Badge>
  <div class="map-tools">
  <Button size="sm" variant="outline" v-if="state.connected&&current&&!retry" :disabled="busy||locked||loading||!grid||!mapId||mapId==='walk'" @click="send('load_map')"><MapPinned/>加载地图并定位</Button>
  <Button size="sm" variant="outline" v-if="state.connected" :disabled="busy||locked||loading||!current||!fresh||!state.mapId||state.cancelling"
    title="保留当前地图和里程计，重新搜索全图并清除旧返航点" @click="send('relocalize')"><LocateFixed/>全局重定位</Button>
  </div>
   </div>
   <PatrolMap ref="patrolMap" v-if="grid" :grid="grid" :state="current" :pose="pose" :path="path" :locked="locked||busy"
     :cloud-map="maps.find(m=>m.id===mapId&&(m.hasCloud||m.staticPoints))"
     :route="waypoints" :task="taskPresent&&task.mapId===mapId?task:null" @pick="addPoint"  :selected="selected"
     @select="selected=$event" @edit="editStation"/>
   <div v-else class="empty">
    <span v-if="error" role="alert">{{error}}</span>
    <LoadingHint v-else-if="mapId||listing"><span role="status">正在加载地图…</span></LoadingHint>
    <a v-else-if="!maps.length" :href="bench.links.collect">前往采集建图</a>
    <span v-else>请选择巡检地图</span>
   </div>
  <div v-if="mapId" class="telemetry" aria-label="机载状态">
    <RobotLocalization :state="state" :map-id="mapId"/>
    <span v-if="fresh&&mapId===onboardMap&&state.runtime">{{serviceLabels[state.runtime.phase]||state.runtime.phase}}</span>
    <span v-if="state.task||state.drive">{{!drive?'导航授权未知':!drive.enabled?'导航未授权':drive.matched?'导航已授权':'导航授权不匹配'}}</span>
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
   <template #more>
    <Button variant="ghost" size="sm" @click="inspection.showModal()">机载诊断</Button>
    <Button variant="ghost" size="sm" v-if="fresh&&state.desiredMap?.id===mapId" :disabled="busy||pending||state.cancelling||state.phase==='uploading'" @click="send('unload_map')">卸载机载地图</Button>
   </template>
   <template #status>
    <Badge v-if="state.connected||locked" class="mission-phase" :class="{
      connected:fresh,
      problem:fresh&&(state.cancelling||['error','recovering'].includes(state.runtime?.phase)),
      failed:fresh&&(task.cancelResult==='rejected'||stopFailed)
    }">{{phaseLabel}}</Badge>
    <Button variant="ghost" size="icon-sm" v-if="locked||!mapId" title="机载诊断" aria-label="机载诊断" @click="inspection.showModal()"><Settings2/></Button>
   </template>
   <template #empty>尚未选择地图</template>
   <template #editor>
    <p v-if="mapId==='walk'" class="note">请选择导航地图</p>
    <span v-if="places.some(p=>p.action&&p.action!=='arrive')" class="note" role="status">真机不执行停留和快照动作</span>
   </template>
   <template #liveExecution="{catalog,routes}">
    <LiveExecution :state="task" :binding="binding" :catalog="catalog" :routes="routes" :compact="diagnosticsOpen"/>
   </template>
   <template #details>
    <label v-if="!locked&&mapId" class="return"><CornerUpLeft/>结束后返回起点<Switch v-model="returnHome" aria-label="结束后返回起点" :disabled="busy"/></label>
    <NavigationExecution v-if="!locked&&current" :state="task"/>
    <MotionDiagnostics v-if="locked" :state="state" :show-body="!stopStatus" @details="diagnosticsOpen=$event"/>
    <dialog ref="inspection" class="inspectDialog" @click.self="inspection.close()">
      <div>
        <Button variant="ghost" size="icon-sm" class="closeInspection" aria-label="关闭诊断" @click="inspection.close()">×</Button>
        <section v-if="fresh&&state.runtime?.components" aria-label="导航组件" class="components">
         <strong>{{serviceLabels[state.runtime.phase]||state.runtime.phase}}</strong>
         <p v-if="state.recoveryEnabled===false">未启用自动恢复</p>
         <p v-if="state.runtime.firstFault&&state.runtime.firstFault.id!==state.runtime.lastFault?.id">初始故障 · {{state.runtime.firstFault.error}}</p>
         <p v-if="state.runtime.lastFault">最近故障 · {{state.runtime.lastFault.error}} {{state.runtime.lastFault.signal}}</p>
         <small v-if="state.runtimeId">运行实例 {{state.runtimeId.slice(0,8)}}</small>
         <dl v-for="(item,name) in state.runtime.components" :key="name">
          <dt>{{name}}</dt><dd>{{componentLabels[item.phase]||item.phase}}</dd>
          <dd v-if="item.error">{{item.error}}</dd>
         </dl>
        </section>
        <OnboardInspection :active-id="onboardMap" :maps="maps" :locked="locked||busy||loading" @select="mapId=$event;inspection.close()"/>
        <MotionDiagnostics v-if="!locked&&(state.connected||state.motion||state.lastMotion)" :state="state"/>
      </div>
    </dialog>
   </template>
   <template #actions>
    <p v-if="state.note&&(state.connected||state.note!=='请先连接 AS2')" class="note" role="status">{{state.note}}</p>
  <p v-if="pending" role="status" class="note">等待机载确认</p>
  <p v-if="state.checkpointError" role="alert">进度保存失败 · {{state.checkpointError}}</p>
  <p v-if="state.uploadError" role="alert">地图传输失败 · {{state.uploadError}}</p>
  <p v-if="task.cancelResult==='rejected'" role="alert">Nav2 未确认取消原目标</p>
  <p v-if="task.review&&taskPresent" class="note">请核对当前站点是否已到达，继续将重新执行该站。</p>
  <p v-if="task.phase==='interrupted'&&ready" class="note">导航已恢复，等待手动继续。</p>
  <p v-else-if="taskPresent&&task.error&&task.error!==state.note" class="note">{{task.error}}</p>
  <p v-if="driveError" role="alert">{{driveError}}</p>
  <p v-if="error" role="alert">{{error}}</p>
    <div v-if="stopStatus" class="stop-feedback">
      <span><Radio/>停止指令</span>
      <span class="receipt" :role="stopFailed?'alert':'status'" :class="{accepted:stopCode===0}">{{stopStatus}}</span>
      <span><Activity/>机身实测</span>
      <span v-if="bodySpeed" class="speed">{{bodySpeed.linear}} m/s · {{bodySpeed.yaw}} rad/s</span>
      <span v-else>暂无实时数据</span>
    </div>
    <NavigationActions v-if="!state.connected" label="连接 AS2" :disabled="busy" @submit="connect"/>
    <NavigationActions v-else-if="retry" label="重试恢复" :disabled="busy||pending" stop-label="停止" @submit="send('retry_navigation')" @stop="send('stop')"/>
    <NavigationActions v-else-if="!locked&&!current" :label="loading?phaseLabel:'加载地图并定位'"
      :disabled="busy||loading||!grid||!mapId||mapId==='walk'" stop-label="停止" @submit="send('load_map')" @stop="send('stop')"/>
    <NavigationActions v-else icons :label="active?'暂停':taskPresent?'继续':patrol?'开始巡检':'开始导航'" :pausing="active"
      :disabled="active?busy:!ready||state.cancelling||(!taskPresent&&!points.length)"
      stop-label="停止"
      @submit="send(active?'pause':taskPresent?'resume':'start')" @stop="send('stop')">
      <Button size="sm" variant="outline" :disabled="!ready||state.cancelling||state.home===null" @click="send('return')"><House/>返航</Button>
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
.map-bar .map-select{min-width:115px;flex:1;max-width:320px;position:relative}
.live-navigation .map-bar .map-select select{appearance:none;width:100%;text-overflow:ellipsis;padding:0 30px 0 34px;height:34px;border:1px solid var(--edge);border-radius:7px;font:inherit;font-weight:550;cursor:pointer}
.map-select svg{position:absolute;left:10px;pointer-events:none;width:16px;color:var(--muted)}
.map-select svg:last-child{left:auto;right:9px}
.map-tools{display:flex;gap:8px;margin-left:auto}
.inspectDialog{padding:0;border:0;border-radius:12px;background:var(--panel,#fff);color:inherit;width:min(460px,90vw)}
.inspectDialog>div{padding:22px}
.components{clear:both;font-size:13px;overflow-wrap:anywhere}
.components dl{display:grid;grid-template-columns:1fr auto;margin:0;padding:5px 0;border-bottom:1px solid var(--edge)}
.components dd{margin:0;color:var(--muted)}
.components dd+dd{grid-column:1/-1;color:var(--danger)}
.closeInspection{float:right;border:0;background:none;font-size:18px;color:var(--muted)}
.return{cursor:pointer}
.return>svg,.stop-feedback svg{width:15px;height:15px;color:var(--muted)}
.return>svg{flex:none}
.return :deep([role=switch]){margin-left:auto}
@container (max-width:500px){
 .map-bar{gap:6px;padding:8px}
 .map-tools{margin-left:0}
 .preview-tag{font-size:12px}
}
.map-bar .preview-tag{padding:3px 8px;border-radius:6px;background:var(--field)}
.live-navigation button:disabled{opacity:.55;cursor:default}
.live-navigation .map-bar button:enabled:hover{border-color:var(--accent);background:var(--tint)}
.empty{display:grid;place-items:center;background:#f1f5fa}
.telemetry :deep(.robotLocation){min-width:0;overflow-wrap:anywhere}
.telemetry :deep(summary){cursor:pointer;color:var(--muted)}
.telemetry :deep(details[open] div){display:flex;gap:4px 14px;flex-wrap:wrap;padding-top:5px}
.telemetry :deep(.robotLocation b){color:#183755}
.telemetry :deep(.robotLocation .tracking){color:#087956}
.telemetry :deep(.robotLocation em){font-style:normal;overflow-wrap:anywhere}
.telemetry{gap:6px 18px;padding:9px 14px;color:var(--muted);font-size:12px;flex-wrap:wrap;border-top:1px solid var(--edge)}
.live-navigation .mission-phase[data-slot]{background:color-mix(in srgb,currentColor 9%,transparent);border:0;color:var(--phase-color,var(--muted));border-radius:20px}
.mission-phase.connected{--phase-color:var(--positive)}
.mission-phase.problem{--phase-color:var(--warning,#925300)}
.mission-phase.failed{--phase-color:var(--danger)}
.mission-phase:before{content:"";width:6px;height:6px;border-radius:50%;background:currentColor}
.path{color:#2869b9}
.stop-feedback{display:grid;grid-template-columns:auto 1fr;gap:7px 8px;font-size:12px;color:var(--muted);line-height:18px;padding:10px 12px;border-radius:9px;background:var(--surface);border:1px solid var(--edge)}
.stop-feedback>:nth-child(odd){display:flex;align-items:center;gap:7px}
.stop-feedback>:nth-child(even){text-align:right;margin:0}
.stop-feedback .receipt{font-weight:600;color:var(--warning,#925300)}
.stop-feedback .accepted{color:var(--positive)}
.stop-feedback [role=alert]{color:var(--danger)}
.stop-feedback .speed{color:var(--ink);font-variant-numeric:tabular-nums}
.live-navigation :deep(.navPanelTitle){border-bottom:1px solid var(--edge);padding:11px 0}
.live-navigation :deep(.navigationPanel .taskModes){background:var(--surface);padding:4px;border:1px solid var(--edge)}
.live-navigation :deep(.navigationPanel .taskModes button[aria-pressed=true]){background:var(--tint);color:var(--accent)}
.live-navigation :deep(.navigationPanel .pointChooser){background:transparent;color:var(--ink);border:1px dashed var(--control-edge,var(--edge))}
.live-navigation :deep(.navigationPanel .pointChooser:hover){background:var(--field)}
.live-navigation :deep(.navigationPanel #patrolList){--row:clamp(44px,6dvh,54px)}
.live-navigation :deep(.navigationPanel .navCommands button){height:40px;font-weight:550}
.live-navigation :deep(.activeTask .navExecutionControls){margin-top:0}
.live-navigation :deep(.navigationPanel .navCommands #go){flex:1.45}
.live-navigation :deep(.navigationPanel .navCommands #cancel){color:var(--danger);border-color:color-mix(in srgb,var(--danger) 35%,transparent);background:color-mix(in srgb,var(--danger) 9%,transparent)}
.live-navigation :deep(.navigationPanel .navCommands #cancel:hover){background:color-mix(in srgb,var(--danger) 18%,transparent)}
@media(max-width:820px){
 .live-navigation{height:auto;grid-template-rows:55dvh auto}
}
.note,[role=alert]{font-size:12px;color:#607087;margin:4px 0}
[role=alert]{color:#ae2831}
.live-navigation.picking{grid-template-columns:1fr;grid-template-rows:minmax(0,1fr);height:calc(100dvh - var(--bench-top))}
.preview-tag{font-size:12px;color:var(--muted)}
</style>
