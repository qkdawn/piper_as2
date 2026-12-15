<script setup>
import DeviceLink from '../components/DeviceLink.vue'
import CaptureMotion from './CaptureMotion.vue'
import {ref,shallowReactive,computed,watch,onMounted,onBeforeUnmount,toRefs,useTemplateRef} from 'vue'
import {sensorRequest} from '../workspace.js'
import {lidar} from '../renderers/scene.js'
import {previewPoints} from './pcd.js'
import {collecting, useDevice} from '../stores/device.js'

const device=useDevice()
const motionInUse=ref(false)
const pointCount=ref(0),stale=ref(false)
const view=shallowReactive({min:0,max:0,cut:null,roof:false,inside:false,blocked:false})
let scene
function syncView(){
  view.min=Math.floor(scene.bounds.min.z*10)/10
  view.max=Math.ceil(scene.bounds.max.z*10)/10
  view.cut=scene.cutZ
  view.roof=scene.autoCut!==null
  view.inside=scene.interior
}
function cut(z){
  scene.cut(typeof z==='number'&&z>=view.max?null:z)
  syncView()
}
function changeView(inside){
  view.blocked=false
  if(inside)view.blocked=!scene.inside()
  else scene.reset()
  syncView()
}
const standalone=location.pathname!=='/sensors/'
const labels={offline:'未连接',idle:'就绪',starting:'正在启动',recording:'采集中',closing:'正在封包',
  processing:'FAST-LIO 建图中',ready:'等待同步',syncing:'同步中',retry:'同步暂停',synced:'已同步',failed:'采集异常'}
const ui=shallowReactive({pending:'', task:{}, error:''})
const busy=computed(()=>!!ui.pending&&ui.pending!=='status')
const active=computed(()=>collecting(ui.task.phase))
const canStart=computed(()=>(standalone||device.connected)&&['idle','synced','failed'].includes(ui.task.phase)&&!busy.value)
const size=n=>n==null?'—':(n/1048576).toFixed(1)+' MiB'
const waiting=computed(()=>ui.task.phase==='offline'&&ui.task.error?.includes('Orin'))
const phaseLabel=computed(()=>busy.value?'正在确认':waiting.value?'Orin 未响应':
  device.connected&&ui.task.phase==='offline'?'采集不可用':labels[ui.task.phase]||'未连接')
const note=computed(()=>{
  const {phase,limit,error,warning}=ui.task
  if(!standalone&&!device.connected&&phase==='offline')return '请先在顶部连接 AS2。'
  return ui.error||error||warning||(
    phase==='synced'?'地图校验通过，已保存到数据中心。':
    phase==='syncing'?'正在无线同步点云，校验通过后自动入库。':
    phase==='processing'?'Orin 正在处理点云与 IMU，原始数据保留在机载端。':
    phase==='recording'?'Orin 正在采集并重建，结束后同步完整地图。':
    phase==='ready'?'等待移动结束后同步完整地图。':
    '最长采集 '+(limit||120)+' 秒，结束后由 Orin 生成完整地图。')
})
const info=computed(()=>{
  const {job,seconds,frames,imu,received}=ui.task
  return [job?'任务 '+job:'',seconds>0?'平均点云 '+(frames/seconds).toFixed(1)+' Hz · IMU '+(imu/seconds).toFixed(1)+' Hz':'',
    received!=null?'已传输 '+size(received):''].filter(Boolean).join(' · ')
})
let revision=0
async function send(action){
  if(busy.value||action==='status'&&ui.pending)return
  const token=++revision
  ui.pending=action
  if(action!=='status'){
    ui.error=''
    device.panel.collecting=true
  }
  try{
    const data=await sensorRequest('./slam',{action},5000)
    if(token!==revision)return
    if(ui.task.phase!==data.phase)ui.error=''
    device.panel.collecting=collecting(data.phase)
    ui.task=data
  }catch(e){
    if(token!==revision)return
    if(action==='status')ui.task={phase:'offline',error:e.message}
    else ui.error=e.message
  }finally{if(token===revision){ui.pending=''}}
}
onMounted(()=>send('status'))
// Status reads the dashboard cache. Only capture needs a low-latency preview.
watch(()=>ui.task.phase==='recording',(recording,_,cleanup)=>{
  const timer=setInterval(()=>send('status'),recording?150:1200)
  cleanup(()=>clearInterval(timer))
},{immediate:true})
onBeforeUnmount(()=>{revision++})

const {task}=toRefs(ui)
const host=useTemplateRef('previewHost')
watch(host,(element,_,cleanup)=>{
  if(!element)return
  scene=lidar(element,{cumulative:true})
  view.blocked=false
  const stop=watch(()=>ui.task.preview,(encoded,_,invalidate)=>{
    const xyz=previewPoints(encoded)
    if(!xyz){stale.value=true;return}
    pointCount.value=xyz.length/3
    stale.value=false
    scene.paint({xyz,cameraInit:encoded.startsWith('pcl:')})
    syncView()
    const timer=setTimeout(()=>stale.value=true,6500)
    invalidate(()=>clearTimeout(timer))
  },{immediate:true})
  cleanup(()=>{stop();scene.dispose();pointCount.value=0})
},{flush:'post'})
</script>

<template>
<Teleport to="#pageActions" defer>
  <DeviceLink v-if="!standalone" :locked="motionInUse||active||busy" @changed="send('status')"/>
</Teleport>
<section id="taskDesk">
  <div class="reconstruction">
    <div v-if="task.preview" class="taskCloud" ref="previewHost" :key="task.job"></div>
    <div class="cloudBar">
      <strong>累计重建点云</strong>
      <span v-if="pointCount">{{ task.phase!=='recording'?'最后一次预览':stale?'等待更新':'回传中' }} · {{ pointCount.toLocaleString() }} 点</span>
      <div v-if="pointCount" class="cloudViews">
        <button v-if="task.preview?.startsWith('pcl:')" :title="view.inside?'返回地图全景':'从空旷处观察，拖动环视，滚轮缩放'" @click="changeView(!view.inside)">{{ view.inside?'外部视角':'内部视角' }}</button>
        <button title="恢复默认取景和自动去顶" @click="changeView(false)">重置视角</button>
      </div>
      <span v-if="view.blocked" class="cloudNotice" role="status">暂未找到足够的内部空间，已保留当前视角</span>
    </div>
    <div v-if="pointCount&&view.max-view.min>.2" class="cloudCut">
      <button v-if="view.roof" :title="view.cut===null?'根据地图高度隐藏顶层':'取消剖切，显示包括顶层在内的全部点云'" @click="cut(view.cut===null?'auto':null)">{{ view.cut===null?'自动去顶':'显示全部' }}</button>
      <span v-else>高度剖切</span>
      <input type="range" aria-label="高度剖切" :min="view.min" :max="view.max" step="0.1" :value="view.cut??view.max" @input="cut($event.target.valueAsNumber)">
      <output>{{ view.cut===null?'全部':view.cut.toFixed(1)+' m' }}</output>
    </div>
    <div v-if="!pointCount" class="cloudIdle" role="status">
      {{ task.preview?'点云数据无效':task.phase==='recording'?'等待 Orin 回传首帧':task.phase==='synced'?'完整地图已保存':active?phaseLabel:'开始采集后显示机载重建点云' }}
    </div>
  </div>
  <aside>
    <div class="captureTask">
      <div class="ws-heading"><h2>机载采集</h2><strong id="taskPhase" role="status" v-text="phaseLabel"></strong></div>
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
        <button id="taskStop" :hidden="task.phase!=='recording'" :disabled="busy" @click="send('stop')">结束采集</button>
        <button id="taskSync" :hidden="task.phase!=='retry'" :disabled="busy" @click="send('sync')">同步到本机</button>
        <a id="taskMap" :hidden="!task.id" :href="'./?replay=latest#map/'+task.id">查看地图</a>
        <a v-if="standalone&&task.phase==='offline'" href="http://127.0.0.1:8765/sensors/">打开工作台</a>
        <a href="./?replay=latest#library">数据中心</a>
      </div>
      <small id="taskInfo" v-if="info" v-text="info"></small>
    </div>
    <CaptureMotion v-if="!standalone" v-model:in-use="motionInUse"/>
  </aside>
</section>
</template>

<style scoped>
.cloudBar{flex-wrap:wrap}
.cloudViews{display:flex;margin-left:auto;gap:8px}
.cloudNotice{width:100%;text-align:right}
.cloudCut{position:absolute;bottom:14px;display:flex;align-items:center;gap:10px;
  padding:6px 12px;background:#13253ceb;border-radius:10px;font-size:13px;font-variant-numeric:tabular-nums}
.cloudCut{right:16px}
.cloudCut button{background:transparent;border:0;color:#8de3ff;padding:2px 0;font-size:inherit}
.cloudCut button:hover{text-decoration:underline}
.cloudCut input{width:clamp(85px,10vw,185px);accent-color:#53cdef}
.cloudCut output{min-width:4.2em;text-align:right}
</style>
