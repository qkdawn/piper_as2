<script setup>
import {shallowReactive,computed,watch,nextTick,toRefs,useTemplateRef} from 'vue'
import {sensorRequest} from '../workspace.js'
import {lidar} from '../renderers/scene.js'
import {previewPoints} from './pcd.js'
import {useRtc} from '../stores/rtc.js'

const props=defineProps({live:Boolean})
const rtc=useRtc()
const mode=defineModel()
const standalone=location.pathname!=='/sensors/'
const dashboard=standalone?'http://127.0.0.1:8765/real':'/real'
const labels={offline:'未连接',idle:'就绪',starting:'正在启动',recording:'采集中',closing:'正在封包',
  processing:'FAST-LIO 建图中',ready:'等待同步',syncing:'同步中',retry:'同步暂停',synced:'已同步',failed:'采集异常'}
const ui=shallowReactive({opening:false, pending:'', task:{}, error:''})
const busy=computed(()=>!!ui.pending&&ui.pending!=='status')
const active=computed(()=>['starting','recording','closing','processing','syncing'].includes(ui.task.phase))
const canStart=computed(()=>['idle','synced','failed'].includes(ui.task.phase)&&!props.live&&!busy.value)
const size=n=>n==null?'—':(n/1048576).toFixed(1)+' MiB'
const waiting=computed(()=>ui.task.phase==='offline'&&ui.task.error?.includes('Orin'))
const phaseLabel=computed(()=>busy.value?'正在确认':waiting.value?'真机已连接 · Orin 未响应':labels[ui.task.phase]||'未连接')
const note=computed(()=>{
  const {phase,limit,error,warning}=ui.task
  return ui.error||error||warning||(
    phase==='synced'?'地图校验通过，已保存到数据中心。':
    phase==='syncing'?'正在无线同步点云，校验通过后自动入库。':
    phase==='processing'?'Orin 正在处理点云与 IMU，原始数据保留在机载端。':
    '最长采集 '+(limit||120)+' 秒，录制时回传配准点云，停止后同步完整地图。')
})
const info=computed(()=>{
  const {job,seconds,frames,imu,received}=ui.task
  return [job?'任务 '+job:'',seconds>0?'平均点云 '+(frames/seconds).toFixed(1)+' Hz · IMU '+(imu/seconds).toFixed(1)+' Hz':'',
    received!=null?'已传输 '+size(received):''].filter(Boolean).join(' · ')
})
const showLink=computed(()=>!standalone&&(rtc.connected||(ui.task.phase==='offline'&&!waiting.value&&!props.live)))
async function connect(){
  if(ui.opening||busy.value)return
  if(rtc.connected){
    rtc.close()
    return
  }
  ui.opening=true
  ui.error='正在建立浏览器无线会话…'
  try{
    await rtc.connect({})
    ui.error=''
    await send('status')
  }catch(e){ui.error=e.message}
  finally{ui.opening=false}
}
let revision=0
async function send(action){
  if(busy.value||action==='status'&&ui.pending)return
  const token=++revision
  ui.pending=action
  if(action!=='status')ui.error=''
  try{
    const data=await sensorRequest('./slam',{action},5000)
    if(token!==revision)return
    if(ui.task.phase!==data.phase)ui.error=''
    ui.task=data
  }catch(e){
    if(token!==revision)return
    if(action==='status')ui.task={phase:'offline',error:e.message}
    else ui.error=e.message
  }finally{if(token===revision){ui.pending=''}}
}
watch(mode,(mode,_,cleanup)=>{
  if(!mode)return
  const poll=()=>{if(!ui.opening)send('status')}
  poll()
  const timer=setInterval(poll,1200)
  cleanup(()=>clearInterval(timer))
},{immediate:true})

const {task,opening}=toRefs(ui)
const host=useTemplateRef('previewHost')
watch(host,(element,_,cleanup)=>{
  if(!element)return
  const scene=lidar(element)
  const stop=watch(()=>ui.task.preview,encoded=>{
    const xyz=previewPoints(encoded)
    if(xyz)scene.paint(xyz,3,false)
  },{immediate:true})
  cleanup(()=>{stop();scene.dispose()})
},{flush:'post'})
function preview(){
  mode.value=false
  nextTick(()=>window.dispatchEvent(new Event('resize')))
}
</script>

<template>
<Teleport to="#pageActions" defer>
  <div class="ws-switch" id="captureMode" :hidden="mode===null">
    <button id="taskMode" :aria-pressed="!!mode" :disabled="live" :title="live?'请先断开实时预览':''" @click="mode=true">机载采集</button>
    <button id="previewMode" :aria-pressed="!mode" :disabled="opening" @click="preview">实时预览</button>
  </div>
</Teleport>
<section id="taskDesk" :hidden="!mode">
  <div class="ws-heading"><h2>机载采集 · 无线建图</h2><strong id="taskPhase" role="status" v-text="phaseLabel"></strong></div>
  <p id="taskNote" v-text="note"></p>
  <div class="taskMetrics">
    <div>已采集<b id="taskTime" v-text="task.seconds==null?'—':Math.floor(task.seconds)+' / '+task.limit+' s'"></b></div>
    <div>点云帧数<b id="taskFrames" v-text="task.frames??'—'"></b></div>
    <div>数据大小<b id="taskSize" v-text="size(task.size)"></b></div>
    <div>地图点数<b id="taskFree" v-text="task.points?.toLocaleString()??'—'"></b></div>
  </div>
  <progress id="taskProgress" :hidden="task.phase!=='syncing'" :value="task.size&&task.received?task.received/task.size:0" max="1"></progress>
  <div class="taskActions">
    <button id="taskStart" :hidden="active" :disabled="!canStart" @click="send('start')">开始采集</button>
    <button id="taskStop" :hidden="task.phase!=='recording'" :disabled="busy" @click="send('stop')">停止并建图</button>
    <button id="browserLink" :hidden="!showLink" :disabled="opening||busy" @click="connect" v-text="rtc.connected?'断开浏览器连接':'浏览器直连'"></button>
    <button id="taskSync" :hidden="task.phase!=='retry'" :disabled="busy" @click="send('sync')">同步到本机</button>
    <a id="taskMap" :hidden="!task.id" :href="'./?replay=latest#map/'+task.id">查看地图</a>
    <a id="taskConnect" :href="dashboard" :hidden="rtc.connected||opening||task.phase!=='offline'||waiting">连接真机</a>
    <a href="./?replay=latest#library">数据中心</a>
  </div>
  <div v-if="mode&&task.preview" class="taskCloud" ref="previewHost">
    <span>机载配准预览 · {{(task.preview.length/16).toLocaleString()}} 点</span>
  </div>
  <small id="taskInfo" v-text="info"></small>
</section>
</template>
