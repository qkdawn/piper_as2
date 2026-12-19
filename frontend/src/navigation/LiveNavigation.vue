<script setup>
import {computed,inject,ref,shallowRef,onMounted,onBeforeUnmount,watch} from 'vue'
import {gridTransform,gridTile} from '../mapping/surface.js'
import {sensorRequest} from '../workspace.js'
import {patrolGrid} from '../services/workspaceRoutes.js'
import {startPatrol} from './livePatrol.js'
import NavigationPanel from './NavigationPanel.vue'
import PatrolStops from './PatrolStops.vue'
import NavigationExecution from './NavigationExecution.js'
import MotionDiagnostics from './MotionDiagnostics.vue'
import PatrolMap from './PatrolMap.vue'
const editor=ref(null)
function focusStation(index){
 const input=editor.value?.querySelectorAll('[data-waypoint] input:first-of-type')[index]
 input?.focus()
 input?.select()
}
const bench=inject('bench')
const maps=shallowRef([]),mapId=ref(''),grid=shallowRef(null)
const state=shallowRef({available:false,phase:'offline'}),error=ref(''),busy=ref(false),points=ref([]),returnHome=ref(true)
const requested=new URLSearchParams(bench.navigationQuery)
const loops=ref(1),patrol=ref(!requested.has('patrolPoint'))
const binding=computed(()=>{
 const g=grid.value,id=mapId.value
 if(!id||!g||(g.mapFrame??g.frame??'map')!=='map'||!/^[a-f0-9]{64}$/.test(g.version))return null
 return {kind:'grid',id,version:g.version,frame:'map',name:maps.value.find(m=>m.id===id)?.name||id}
})
const targets=computed(()=>patrol.value?points.value:points.value.slice(0,1))
const places=computed(()=>targets.value.map(p=>({...p,yaw:p.yaw===''?null:p.yaw})))
const waypoints=computed(()=>places.value.map(p=>[p.x,p.y,p.yaw]))
function applyPlaces(selection){
 if(locked.value||busy.value)return
 patrol.value=selection.patrol
 points.value=selection.points.map(p=>({...p}))
 loops.value=selection.loops
}
function addPoint(x,y){
 if(patrol.value)points.value.push({x,y,yaw:null})
 else points.value.splice(0,1,{x,y,yaw:null})
}
const active=computed(()=>['running','starting','canceling','returning'].includes(state.value.phase))
const loading=computed(()=>['uploading','loading','localizing'].includes(state.value.phase))
const resumable=computed(()=>['paused','failed'].includes(state.value.phase))
const taskPresent=computed(()=>(active.value||resumable.value)&&Array.isArray(state.value.waypoints)&&state.value.waypoints.length>0)
const locked=computed(()=>active.value||taskPresent.value)
const current=computed(()=>state.value.mapId===mapId.value?state.value:null)
const ready=computed(()=>!busy.value&&!active.value&&!loading.value&&current.value?.available)
const labels={uploading:'正在传输地图',loading:'正在加载地图',localizing:'正在自动定位',idle:'待巡检',failed:'未完成',stopped:'已停止',offline:'机载导航未连接',ready:'待命',running:'巡检中',starting:'正在启动',paused:'已暂停',arrived:'已完成',blocked:'未完成',error:'运行异常',canceled:'已停止',returning:'返航中',canceling:'正在停车'}
const path=computed(()=>current.value?.path||[])
const pose=computed(()=>current.value?.pose)
let timer,disposed=false,polling=false,sequence=0
async function refresh(){
 if(polling)return
 polling=true
 const ticket=sequence
 try{
  const next=await sensorRequest('/api/navigation/state',undefined,5000)
  if(ticket===sequence)state.value=next
 }catch(e){if(ticket===sequence)state.value={available:false,phase:'offline',note:e.message}}finally{polling=false}
}
async function mapList(){
 try{
  const list=await sensorRequest('/sensors/maps/list')
  maps.value=list.filter(patrolGrid)
  const id=requested.get('mapId')
  if(mapId.value)return
  if(id&&!maps.value.some(m=>m.id===id)){
   error.value='所选地图不可用，请重新选择。'
   return
  }
  mapId.value=id||state.value.mapId||maps.value[0]?.id||''
 }catch(e){error.value=e.message}
}
watch(mapId,async (id,_,onCleanup)=>{
 let stale=false
 onCleanup(()=>{stale=true})
 points.value=[];loops.value=1;grid.value=null;error.value=''
 if(!id)return
 try{
  const item=await sensorRequest('/sensors/maps/grid?id='+encodeURIComponent(id))
  if(stale)return
  grid.value={...item,...gridTransform(item),tile:gridTile(item,0xff584533,0xfff0e8e1,0xffffffff)}
 }catch(e){if(!stale)error.value=e.message}
})
watch(()=>[state.value.epoch,state.value.mapId,taskPresent.value],()=>{if(taskPresent.value&&state.value.mapId)mapId.value=state.value.mapId})

async function send(op){
 if(busy.value)return
 if(op==='load_map'&&(locked.value||!mapId.value||mapId.value==='walk'))return
 busy.value=true;error.value=''
 try{
  let body={op}
  if(op==='return'||op==='load_map')body.mapId=mapId.value
  if(op==='start')body=startPatrol(mapId.value,waypoints.value,patrol.value?loops.value:1,{returnHome:returnHome.value,pose:pose.value})
  const reply=await sensorRequest('/api/navigation/control',body)
  if(op!=='load_map'&&reply.error)throw Error(reply.error)
  sequence++
  state.value=reply
  await refresh()
 }catch(e){error.value=e.message}finally{busy.value=false}
}
onMounted(async()=>{await refresh();await mapList();if(!disposed)timer=setInterval(refresh,1000)})
onBeforeUnmount(()=>{disposed=true;clearInterval(timer)})
</script>

<template>
 <section class="live-navigation" aria-label="真机导航巡检">
  <div class="map-view">
   <div class="map-bar">
  <label>地图 <select v-model="mapId" :disabled="locked||busy" aria-label="巡检地图"><option value="">选择已保存地图</option><option v-for="m in maps" :key="m.id" :value="m.id">{{m.name||m.id}}</option></select></label>
  <button :disabled="busy||locked||loading||!mapId||mapId==='walk'||!state.connected" @click="send('load_map')">加载地图并定位</button>
   </div>
   <PatrolMap v-if="grid" :grid="grid" :pose="pose" :path="path" :locked="locked||busy"
     :route="taskPresent?(current?.waypoints||[]):waypoints" @pick="addPoint" @select="focusStation"/>
   <div v-else class="empty">
    <a v-if="!maps.length" :href="bench.links.collect">前往采集建图</a>
    <span v-else>{{error|| (mapId?'正在加载地图…':'请选择巡检地图')}}</span>
   </div>
  <div v-if="mapId" class="telemetry" role="status">
    <span class="position" :class="{active:pose}">{{pose?'机载定位 '+pose.slice(0,2).map(x=>x.toFixed(2)).join(', ')+' m · '+Math.round(pose[2]*180/Math.PI)+'°':'暂无机载位姿'}}</span>
    <span class="path" :class="{active:path.length}">{{path.length?'机载路径 '+path.length+' 点':'暂无机载路径'}}</span>
    <span v-if="current?.age!=null">快照距今 {{current.age.toFixed(1)}} 秒</span>
  </div>
  </div>
  <div class="patrol-controls">
   <div ref="editor" class="scroll">
  <NavigationExecution v-if="current&&locked" :state="current"/>
  <p v-if="!maps.length" class="note">暂无地图，请先前往采集建图保存地图。</p>
  <p v-if="mapId==='walk'" class="note">机载定位需选择采集建图中保存的导航地图。</p>
  <NavigationPanel v-if="mapId&&!locked" onboard :binding="binding" :points="places" :patrol="patrol"
                   v-model:loops="loops" :locked="busy" @mode="patrol=$event" @apply="applyPlaces">
   <template #editor>
    <PatrolStops :points="targets" :single="!patrol" :locked="busy" @change="points=$event">
     <template #columns>
      <div class="columns" :class="{single:!patrol}"><span>X (m)</span><span>Y (m)</span><span>朝向 (°)</span></div>
     </template>
     <template #empty><div class="hint">在地图上点击选点，或手动添加坐标</div></template>
     <template #default="{point:p,index:i}">
      <input v-model.number="p.x" type="number" step="0.01" :disabled="busy" :aria-label="'第'+(i+1)+'站 X'">
      <input v-model.number="p.y" type="number" step="0.01" :disabled="busy" :aria-label="'第'+(i+1)+'站 Y'">
      <input v-model.number="p.yaw" type="number" step="1" placeholder="自由" :disabled="busy" :aria-label="'第'+(i+1)+'站朝向'">
     </template>
    </PatrolStops>
    <button class="add" aria-label="添加巡检点" v-if="patrol||!targets.length" :disabled="busy" @click="addPoint(0,0)">添加巡检点</button>
    <span v-if="places.some(p=>p.action&&p.action!=='arrive')" class="note" role="status">机载仅执行站点与朝向，路线中的停留和快照动作仅保存在资料库。</span>
   </template>
  </NavigationPanel>
  <label v-if="!taskPresent" class="return"><input v-model="returnHome" type="checkbox" :disabled="active||busy">完成后返回本次起点和朝向</label>
  <NavigationExecution v-if="current&&!locked" :state="current"/>
  <MotionDiagnostics v-if="state.connected||state.motion||state.lastMotion" :state="state"/>
   </div>
   <div class="footer">
    <div class="phase" :class="{connected:state.connected}">{{labels[state.phase]||state.phase}}</div>
    <p v-if="state.note" class="note" role="status">{{state.note}}</p>
  <p v-if="state.pending && state.pending!==state.ack" role="status" class="note">指令已发送，等待机载确认</p>
  <p v-if="error" role="alert">{{error}}</p>
  <div class="actions">
   <button v-if="!taskPresent" :disabled="!ready||!targets.length" @click="send('start')">开始巡检</button>
   <button v-if="active" :disabled="busy" @click="send('pause')">暂停</button>
   <button v-if="taskPresent&&resumable" :disabled="busy||state.cancelling||!state.available" @click="send('resume')">继续</button>
   <button :disabled="busy||!state.connected" @click="send('stop')">停止</button>
   <button :disabled="!ready||state.cancelling||state.home===null" @click="send('return')">返航</button>
  </div>
   </div>
  </div>
 </section>
</template>
<style scoped>
.live-navigation{display:grid;grid-template-columns:minmax(0,1fr) clamp(348px,27vw,410px);height:calc(100dvh - var(--bench-top));margin:calc(-1 * var(--pad));background:white;font-size:13px}
.map-view,.patrol-controls{display:grid;min-height:0;min-width:0}
.map-view{grid-template-rows:auto minmax(0,1fr) auto}
.map-bar,.map-bar label,.actions,.return,.telemetry{display:flex;align-items:center;gap:9px}
.map-bar{padding:10px 14px;border-bottom:1px solid var(--edge);flex-wrap:wrap}
.map-bar label{min-width:0;flex:1 1 160px;font-weight:600}
.map-bar select{min-width:0;flex:1;max-width:360px;text-overflow:ellipsis}
.map-bar :is(button,select),.actions button,.add,.scroll :deep(#patrolLoops){
 border:1px solid #d4deeb;border-radius:7px;padding:0 10px;height:32px;font:inherit;background:white;color:#243854;font-size:13px
}
.map-bar button:enabled,.add{color:var(--brand)}
.live-navigation button:disabled{opacity:.55;cursor:default}
.live-navigation button:enabled:hover{border-color:var(--brand);background:#edf4ff}
.empty{display:grid;place-items:center;background:#f1f5fa}
.telemetry{gap:18px;padding:9px 14px;color:#53657c;font-size:12px;flex-wrap:wrap;border-top:1px solid var(--edge)}
.telemetry span:before,.phase:before{content:"";display:inline-block;width:7px;height:7px;border-radius:50%;background:#96a5b8;margin-right:6px}
.position.active:before{background:#df690d}
.path.active:before{background:#168ace}
.phase.connected:before{background:#15956d}
.patrol-controls{grid-template-rows:minmax(0,1fr) auto;border-left:1px solid var(--edge)}
.scroll,.footer{padding:0 16px 14px;overflow:auto;scrollbar-width:thin;overflow-wrap:anywhere}
.scroll .navigationPanel{border:0;padding:0;overflow:visible;gap:12px}
.scroll :deep(.navSetup){gap:10px}
.scroll :deep(.navPanelTitle strong),.scroll :deep(.diagnostics header strong){font-size:16px}
.scroll :deep(#patrolLoops){width:76px}
.scroll :deep(.stopNumber){background:#e9f1ff;color:var(--brand)}
.scroll :deep(#patrolList){max-height:clamp(216px,32vh,360px)}
.scroll :deep(#patrolList li){height:36px}
.scroll :deep(#patrolList input){appearance:textfield;font:inherit;font-size:13px;text-align:center;padding:5px 1px;border:1px solid var(--edge);border-radius:5px;background:#fafbfd;color:inherit}
.scroll :deep(#patrolList input::-webkit-inner-spin-button){appearance:none}
.scroll :deep(#patrolList input:focus){background:white;outline:2px solid #4583ea}
.hint{text-align:center;padding:14px 4px;color:#65758b;background:#f6f8fb;border-radius:7px;font-size:12px}
.scroll :deep(.taskModes button[aria-pressed=false]){background:transparent;box-shadow:none;color:#55667b}
.scroll :deep(.taskModes button[aria-pressed=true]){background:white;color:var(--brand);font-weight:600}
.scroll :deep(.patrolEditor li:focus-within){background:#edf4ff}
.scroll :deep(.patrolEditor li:focus-within .stopNumber){background:var(--brand);color:white}
.columns{display:grid;grid-template-columns:repeat(3,1fr);padding:0 90px 3px 28px;color:#53657c;font-size:12px;text-align:center}
.columns.single{padding-right:32px}
.add{background:#f1f6ff;border-color:#dbe8fa}
.add:before{content:"＋";margin-right:4px}
.return{margin:14px 0;font-size:13px}
.footer{border-top:1px solid var(--edge);padding-top:12px;max-height:42vh}
.phase{font-weight:600}
.actions{margin-top:10px}
.actions button{height:36px;flex:1}
.actions button:first-child{background:var(--brand);color:white;flex:2}
.actions button:first-child:enabled:hover{background:#174da9}
.note,[role=alert]{font-size:12px;color:#607087;margin:4px 0}
[role=alert]{color:#ae2831}
</style>
