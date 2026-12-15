<script setup>
import DeviceLink from '../components/DeviceLink.vue'
import CaptureMotion from './CaptureMotion.vue'
import {ref,shallowRef,shallowReactive,computed,inject,watch,onMounted,onBeforeUnmount,toRefs} from 'vue'
import {sensorRequest,SvgIcon} from '../workspace.js'
import {useVideo} from '../composables/useVideo.js'
import CumulativeCloud from './CumulativeCloud.vue'
import {previewPoints} from './pcd.js'
import {collecting, useDevice} from '../stores/device.js'

const device=useDevice()
const motionInUse=ref(false)
const pointCount=ref(0),stale=ref(false)
const frame=shallowRef(null)
const standalone=location.pathname!=='/sensors/'
const bench=inject('bench',{env:'real'})
const real=computed(()=>bench.env==='real')
const cameraMain=ref(false)
const {visible,state,label,status,toggle}=useVideo(computed(()=>!standalone&&real.value&&device.connected))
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
    phase==='synced'?'机载点云校验通过，已保存到数据中心。':
    phase==='syncing'?'正在无线同步点云，校验通过后自动入库。':
    phase==='processing'?'Orin 正在处理点云与 IMU，原始数据保留在机载端。':
    phase==='recording'?'Orin 正在采集并重建，结束后同步三维点云。':
    phase==='ready'?'等待移动结束后同步三维点云。':
    '最长采集 '+(limit||120)+' 秒，结束后同步机载点云。')
})
const info=computed(()=>{
  const {job,seconds,frames,imu,received}=ui.task
  return [job?'任务 '+job:'',seconds>0&&frames!=null&&imu!=null?'平均点云 '+(frames/seconds).toFixed(1)+' Hz · IMU '+(imu/seconds).toFixed(1)+' Hz':'',
    received!=null?'已传输 '+size(received):''].filter(Boolean).join(' · ')
})
let revision=0
async function send(action){
  if(!real.value||busy.value||action==='status'&&ui.pending)return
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
    // Preserve the last snapshot and counters through the phase-only stop
    // acknowledgment and final sync. Never carry a snapshot into another job.
    const sameJob=ui.task.job&&ui.task.job===data.job
    if(action==='stop'&&data.phase==='closing')ui.task={...ui.task,...data}
    else if(sameJob&&['closing','processing','ready','syncing','synced','retry'].includes(data.phase)){
      const {preview,seconds,limit,frames,imu}=ui.task
      ui.task={preview,seconds,limit,frames,imu,...data}
    }else ui.task=data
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
const result=shallowRef(null)
const recording=computed(()=>result.value?.dataset||ui.task.grid?.dataset)
const resultNote=computed(()=>{
  const map=result.value
  if(map?.message)return map.message
  if(map?.phase==='saved')return map.planReason
  if(map?.phase==='running'||map?.phase==='stopping')return map.stage==='verify'?'正在校验同次录包':'正在从同次录包生成导航栅格'
  if(ui.task.grid?.pending)return '等待本机建图服务核对原包'
  return ui.task.grid?.message||'仅凭 PCD 无法生成导航栅格，请使用同次原始录包建图。'
})
watch(()=>ui.task.phase==='synced'?[ui.task.id,ui.task.job,ui.task.grid?.id,ui.task.grid?.pending].join('/'):null,
  (key,_,cleanup)=>{
    result.value=null
    if(!key||!ui.task.job||ui.task.grid?.pending)return
    const {job,id,grid}=ui.task
    let stopped=false,timer
    cleanup(()=>{stopped=true;clearTimeout(timer)})
    const matches=item=>item.remote===job&&item.pcd===id&&(!grid?.id||grid.id===item.id)
    async function update(){
      try{
        const current=grid?.id?await sensorRequest('./maps/status'):null
        if(stopped)return
        if(current&&matches(current)&&current.phase!=='saved'){
          result.value=current
          if(['running','stopping','ready'].includes(current.phase))timer=setTimeout(update,1400)
          return
        }
        const maps=await sensorRequest('./maps/list')
        if(!stopped)result.value=maps.find(matches)||null
      }catch{
        if(!stopped){
          result.value={message:'暂时无法读取本机建图结果'}
          timer=setTimeout(update,4500)
        }
      }
    }
    update()
  })
watch(()=>ui.task.preview?(ui.task.job??''):null,(job,_,cleanup)=>{
  if(job===null)return
  const stop=watch(()=>ui.task.preview,(encoded,_,invalidate)=>{
    const xyz=previewPoints(encoded)
    if(!xyz){stale.value=true;return}
    pointCount.value=xyz.length/3
    stale.value=false
    frame.value={xyz,cameraInit:encoded.startsWith('pcl:')}
    const timer=setTimeout(()=>stale.value=true,6500)
    invalidate(()=>clearTimeout(timer))
  },{immediate:true})
  cleanup(()=>{stop();frame.value=null;pointCount.value=0})
},{immediate:true,flush:'post'})
</script>

<template>
<Teleport to="#pageActions" defer>
  <DeviceLink v-if="real&&!standalone" :locked="motionInUse||active||busy" @changed="send('status')"/>
</Teleport>
<section v-if="real" id="taskDesk">
  <div id="captureStage" :data-main="cameraMain?'camera':'cloud'">
  <div class="reconstruction" :class="{captureInset:cameraMain}">
    <CumulativeCloud :key="task.job" :frame="frame">
      <strong>累计重建点云</strong>
      <span v-if="pointCount">{{ task.phase!=='recording'?'最后一次预览':stale?'等待更新':'回传中' }} · {{ pointCount.toLocaleString() }} 点</span>
    </CumulativeCloud>
    <div v-if="!pointCount" class="cloudIdle" role="status">
      {{ task.preview?'点云预览不可用':task.phase==='recording'?'等待 Orin 回传首帧':task.phase==='synced'?'机载点云已保存':active?phaseLabel:cameraMain?'等待点云':'开始采集后显示机载重建点云' }}
    </div>
    <button v-if="cameraMain" class="captureSwap" aria-label="将采集点云切换为主视图" title="将采集点云切换为主视图" @click="cameraMain=false"><SvgIcon name="expand"/></button>
  </div>
  <div v-if="!standalone" class="captureCamera" :class="{captureInset:!cameraMain}">
    <video autoplay muted playsinline id="camera-frame" ref="video" aria-label="机械狗前置相机画面" aria-describedby="camera-status" :hidden="!visible"></video>
    <div class="cameraEmpty" v-if="!visible"><SvgIcon name="cam" :size="36"/></div>
    <span id="camera-status" role="status" :data-state="state">前置相机 · {{ status }}</span>
    <button v-if="cameraMain" id="camera-toggle" @click="toggle">{{ label }}</button>
    <button v-else class="captureSwap" aria-label="将前置相机切换为主视图" title="将前置相机切换为主视图" @click="cameraMain=true"><SvgIcon name="expand"/></button>
  </div>
  </div>
  <aside>
    <div class="captureTask">
      <div class="ws-heading"><h2>机载采集</h2><strong id="taskPhase" role="status" v-text="phaseLabel"></strong></div>
      <p id="taskNote" v-text="note"></p>
      <div class="taskMetrics" v-if="task.phase!=='synced'||task.seconds!=null||task.points">
        <div>已采集<b id="taskTime" v-text="task.seconds==null?'—':Math.floor(task.seconds)+' / '+task.limit+' s'"></b></div>
        <div>点云帧数<b id="taskFrames" v-text="task.frames??'—'"></b></div>
        <div>数据大小<b id="taskSize" v-text="size(task.size)"></b></div>
        <div>地图点数<b id="taskFree" v-text="task.points?.toLocaleString()??'—'"></b></div>
      </div>
      <progress id="taskProgress" :hidden="task.phase!=='syncing'" :value="task.size&&task.received?task.received/task.size:0" max="1"></progress>
      <dl v-if="task.phase==='synced'&&task.id" class="captureResults">
        <dt>原始录包</dt>
        <dd><a v-if="recording" :href="'./?replay=latest#view/'+recording">查看本机录包</a><template v-else>{{ task.job?'机载保留':'未同步' }}</template></dd>
        <dt>三维点云</dt><dd><a id="taskMap" :href="'./?replay=latest#map/'+task.id">查看 PCD</a></dd>
        <dt>导航栅格</dt>
        <dd>
          <a v-if="result?.phase==='saved'" :href="'./?replay=latest#map/'+result.id">查看栅格</a>
          <a v-else-if="result?.id" :href="'./?replay=latest#map/offline/'+result.dataset">查看建图任务</a>
          <template v-else>{{ task.grid?.pending?'待核对':'未生成' }}</template>
        </dd>
        <dd v-if="resultNote" class="captureNote" role="status">{{ resultNote }}</dd>
      </dl>
      <div class="taskActions">
        <button id="taskStart" :hidden="active" :disabled="!canStart" @click="send('start')">开始采集</button>
        <button id="taskStop" :hidden="task.phase!=='recording'" :disabled="busy" @click="send('stop')">结束采集</button>
        <button id="taskSync" :hidden="task.phase!=='retry'" :disabled="busy" @click="send('sync')">同步到本机</button>
        <a v-if="result?.plannable" id="taskPlan" :href="'./?replay=latest#map/plan/'+result.id">导航规划</a>
        <a v-else-if="task.phase==='synced'&&!result?.id" href="./?replay=latest#map/offline">已有录包建图</a>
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
#taskDesk{height:calc(100dvh - var(--bench-top,106px));min-height:430px}
#taskDesk aside{min-height:0}
#taskDesk :deep(.motionRates span){font-size:inherit;color:inherit}
#taskDesk :deep(.motionRates .speed-values){font-size:11px}
#captureStage{position:relative;overflow:hidden;background:#101d2f;container-type:inline-size}
#captureStage>div{position:absolute;inset:0}
#captureStage>.captureInset{inset:auto 16px 70px auto;z-index:1;width:clamp(198px,30cqw,340px);
  aspect-ratio:16/9;border:1px solid #ffffff50;border-radius:12px;box-shadow:0 6px 24px #07122266;overflow:hidden}
.captureCamera{background:#0b1729;color:white}
.captureCamera video,.cameraEmpty{width:100%;height:100%;object-fit:contain}
.cameraEmpty{display:grid;place-items:center;color:#7e97b9}
#camera-status,#camera-toggle{position:absolute;top:14px;right:16px}
#camera-status{right:auto;left:16px;padding:6px 9px;border-radius:7px;background:#13253ceb;color:white;font-size:13px}
#camera-status[data-state=stale]{background:#9b4512}
#camera-status[data-state=online]::before{display:inline-block;background:#49e1ae}
#captureStage .captureSwap{position:absolute;inset:0;display:flex;align-items:start;justify-content:end;
  padding:11px;color:white;background:transparent;border:none;cursor:pointer}
#captureStage .captureSwap:hover{box-shadow:inset 0 0 0 2px #70b8ff;border-radius:11px}
#captureStage .captureSwap:focus-visible{outline:3px solid #70b8ff;outline-offset:-4px}
.captureInset #camera-status,.captureInset :deep(.cloudBar){left:10px;top:9px;font-size:12px;padding:2px 4px}
#taskDesk .captureInset .cloudBar strong{font-size:12px}
.captureInset :deep(.cloudViews),.captureInset :deep(.cloudCut),.captureInset :deep(.cloudNotice),.captureInset :deep(.cloudBar span){display:none}
.captureResults{display:grid;grid-template-columns:1fr auto;gap:9px;margin:12px 0 4px;padding-top:12px;border-top:1px solid var(--edge)}
.captureResults dd{margin:0;text-align:right}
.captureResults a{color:var(--brand)}
.captureResults .captureNote{grid-column:1/-1;color:var(--muted);text-align:left;line-height:1.5}
@media(max-height:800px){
  #taskDesk :is(.captureTask,.captureMotion){padding-block:12px}
  #taskDesk .taskMetrics{padding:9px 12px;row-gap:6px}
  #taskDesk :deep(.motionKeys button){height:39px}
  #taskDesk :deep(.motionRates){margin-block:5px 9px}
}
@media(max-width:700px){#taskDesk{height:auto}}
</style>
