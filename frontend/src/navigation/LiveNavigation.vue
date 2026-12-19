<script setup>
import {computed,inject,ref,shallowRef,onMounted,onBeforeUnmount,watch,nextTick} from 'vue'
import {gridTransform,gridTile} from '../mapping/surface.js'
import {sensorRequest} from '../workspace.js'
import {patrolGrid} from '../services/workspaceRoutes.js'
import {startPatrol} from './livePatrol.js'
import NavigationPanel from './NavigationPanel.vue'
import '../styles/navigation-panel.css'
import NavigationExecution from './NavigationExecution.js'
import MotionDiagnostics from './MotionDiagnostics.vue'
const bench=inject('bench')
const maps=shallowRef([]),mapId=ref(''),grid=shallowRef(null),canvas=ref(null)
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
function movePoint(i,delta){
 points.value.splice(i+delta,0,...points.value.splice(i,1))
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
  grid.value={...item,...gridTransform(item),tile:gridTile(item,0xff65564b,0xffbeb4aa,0xfff5f0eb)}
  await nextTick();draw()
 }catch(e){if(!stale)error.value=e.message}
})
function draw(){
 const g=grid.value,c=canvas.value
 if(!g||!c)return
 if(c.width!==g.width||c.height!==g.height){c.width=g.width;c.height=g.height}
 const ctx=c.getContext('2d'),at=g.toCanvas
 ctx.drawImage(g.tile,0,0)
 const line=path.value
 if(line?.length){ctx.strokeStyle='#168ace';ctx.lineWidth=2;ctx.beginPath();line.forEach((p,i)=>{const [x,y]=at(p);i?ctx.lineTo(x,y):ctx.moveTo(x,y)});ctx.stroke()}
 const route=taskPresent.value?(current.value?.waypoints||[]):waypoints.value
 route.forEach((p,i)=>{const [x,y]=at(p);ctx.fillStyle='#1477db';ctx.beginPath();ctx.arc(x,y,4,0,Math.PI*2);ctx.fill();ctx.font='12px sans-serif';ctx.fillText(String(i+1),x+5,y-4)})
 if(pose.value){const p=pose.value,[x,y]=at(p),yaw=p[2]-(g.yaw||0);ctx.fillStyle='#d47020';ctx.beginPath();ctx.arc(x,y,4,0,Math.PI*2);ctx.fill();ctx.strokeStyle='#d47020';ctx.beginPath();ctx.moveTo(x,y);ctx.lineTo(x+10*Math.cos(yaw),y-10*Math.sin(yaw));ctx.stroke()}
}
function pick(event){
 if(locked.value||busy.value||!grid.value)return
 const g=grid.value,b=canvas.value.getBoundingClientRect()
 const [x,y]=g.toMap((event.clientX-b.left)*g.width/b.width,(event.clientY-b.top)*g.height/b.height)
 addPoint(+x.toFixed(3),+y.toFixed(3))
}
watch(()=>[state.value.epoch,state.value.mapId,taskPresent.value],()=>{if(taskPresent.value&&state.value.mapId)mapId.value=state.value.mapId})
watch([targets,state],draw,{deep:true,flush:'post'})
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
  <canvas v-if="grid" :style="{'--ratio':grid.width/grid.height}"  ref="canvas" aria-label="点击地图添加巡检点" @click="pick"/>
  <div v-if="mapId" class="telemetry" role="status">
    <span class="position">{{pose?'机载定位 '+pose.slice(0,2).map(x=>x.toFixed(2)).join(', ')+' m · '+Math.round(pose[2]*180/Math.PI)+'°':'暂无机载位姿'}}</span>
    <span class="path">{{path.length?'机载路径 '+path.length+' 点':'暂无机载路径'}}</span>
    <span v-if="current?.age!=null">快照距今 {{current.age.toFixed(1)}} 秒</span>
  </div>
   <a v-if="!maps.length" :href="bench.links.collect">前往采集建图</a>
  </div>
  <div class="patrol-controls">
  <div class="heading"><strong>巡检任务</strong><span>{{labels[state.phase]||state.phase}}</span></div>
  <p v-if="state.note" class="note" role="status">{{state.note}}</p>
  <label>地图 <select v-model="mapId" :disabled="locked||busy" aria-label="巡检地图"><option value="">选择已保存地图</option><option v-for="m in maps" :key="m.id" :value="m.id">{{m.name||m.id}}</option></select></label>
  <button :disabled="busy||locked||loading||!mapId||mapId==='walk'||!state.connected" @click="send('load_map')">加载地图并定位</button>
  <p v-if="!maps.length" class="note">暂无地图，请先前往采集建图保存地图。</p>
  <p v-if="mapId==='walk'" class="note">机载定位需选择采集建图中保存的导航地图。</p>
  <NavigationPanel v-if="mapId&&!locked" onboard :binding="binding" :points="places" :patrol="patrol"
                   v-model:loops="loops" :locked="busy" @mode="patrol=$event" @apply="applyPlaces">
   <template #editor>
    <span class="note">点击地图选点，坐标单位为米。朝向留空可自由停靠。</span>
    <ol>
     <li v-for="(p,i) in targets" :key="i">
      <span>{{i+1}}</span>
      <input v-model.number="p.x" type="number" step="0.01" :disabled="busy" :aria-label="'第'+(i+1)+'站 X'">
      <input v-model.number="p.y" type="number" step="0.01" :disabled="busy" :aria-label="'第'+(i+1)+'站 Y'">
      <input v-model.number="p.yaw" type="number" step="1" placeholder="朝向 °" :disabled="busy" :aria-label="'第'+(i+1)+'站朝向'">
      <button v-if="i" :disabled="busy" @click="movePoint(i,-1)" :aria-label="'上移第'+(i+1)+'站'">↑</button>
      <button v-if="i<targets.length-1" :disabled="busy" @click="movePoint(i,1)" :aria-label="'下移第'+(i+1)+'站'">↓</button>
      <button :disabled="busy" @click="points.splice(i,1)" :aria-label="'删除第'+(i+1)+'站'">×</button>
     </li>
    </ol>
    <button v-if="patrol||!targets.length" :disabled="busy" @click="addPoint(0,0)">添加巡检点</button>
    <span v-if="places.some(p=>p.action&&p.action!=='arrive')" class="note" role="status">机载仅执行站点与朝向，路线中的停留和快照动作仅保存在资料库。</span>
   </template>
  </NavigationPanel>
  <label v-if="!taskPresent" class="return"><input v-model="returnHome" type="checkbox" :disabled="active||busy">完成后返回本次起点和朝向</label>
  <div class="actions">
   <button v-if="!taskPresent" :disabled="!ready||!targets.length" @click="send('start')">开始巡检</button>
   <button v-if="active" :disabled="busy" @click="send('pause')">暂停</button>
   <button v-if="taskPresent&&resumable" :disabled="busy||state.cancelling||!state.available" @click="send('resume')">继续</button>
   <button :disabled="busy||!state.connected" @click="send('stop')">停止</button>
   <button :disabled="!ready||state.cancelling||state.home===null" @click="send('return')">返航</button>
  </div>
  <p v-if="state.pending && state.pending!==state.ack" role="status" class="note">指令已发送，等待机载确认</p>
  <p v-if="error" role="alert">{{error}}</p>
  <MotionDiagnostics :state="state"/>
  <NavigationExecution v-if="current" :state="current"/>
  </div>
 </section>
</template>
<style scoped>
.live-navigation{display:grid;grid-template-columns:minmax(0,1fr) minmax(320px,30%);gap:16px;height:calc(100dvh - var(--bench-top) - 2 * var(--pad))}.heading{display:flex;justify-content:space-between;gap:8px;margin-bottom:12px}.heading span,.note,small{font-size:12px;color:#66758a}.live-navigation label{display:flex;align-items:center;gap:8px}.live-navigation select{min-width:0;flex:1}.live-navigation canvas{width:min(100%,calc((100dvh - var(--bench-top) - 2 * var(--pad) - 76px) * var(--ratio)));height:auto;display:block;cursor:crosshair;background:#aab4be}.live-navigation ol{padding:0;list-style:none}.live-navigation li{display:flex;gap:5px;align-items:center;margin:6px 0}.live-navigation li input{width:0;min-width:0;flex:1;padding:5px}.live-navigation li button{padding:4px 7px}.return{margin:12px 0;font-size:12px}.actions{display:flex;gap:6px;flex-wrap:wrap;margin-bottom:10px}.live-navigation [role=alert]{color:#a52929;font-size:12px}
.map-view,.patrol-controls{min-height:0;border-radius:12px;border:1px solid var(--edge);background:white}
.map-view{display:flex;flex-direction:column;align-items:center;justify-content:center;gap:12px;background:#f4f7fa;padding:12px}
.patrol-controls{overflow:auto;padding:20px;font-size:14px;overflow-wrap:anywhere}
.patrol-controls :is(input:not([type=checkbox]),select,button){min-width:0;max-width:100%;border:1px solid var(--edge);border-radius:7px;padding:7px 9px;background:white;color:inherit;font:inherit}
.patrol-controls button:disabled{opacity:.52;cursor:default}
.patrol-controls button:not(:disabled):hover{border-color:var(--brand)}
.patrol-controls>button{margin-top:10px;width:100%}
.patrol-controls .navigationPanel{border:0;padding:0;overflow:visible}
.patrol-controls :deep(#patrolLoops){width:80px;padding:6px;border:1px solid var(--edge);border-radius:7px}
.telemetry{display:flex;gap:12px;flex-wrap:wrap;justify-content:center;font-size:12px}
.position{color:#9d4900}.path{color:#006aa9}
.actions{margin-top:12px;position:sticky;top:0;z-index:1;background:white;padding:6px 0}.actions button:first-child{background:var(--brand);color:white;flex:1}
.note{line-height:1.6;margin:8px 0}
@media(max-width:890px){.live-navigation{grid-template-columns:1fr;height:auto}.map-view{min-height:240px}}
</style>
