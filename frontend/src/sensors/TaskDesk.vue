<script setup>
import CaptureStage from './CaptureStage.vue'
import CaptureSource from './CaptureSource.vue'
import CaptureMotion from './CaptureMotion.vue'
import {ref,shallowRef,shallowReactive,computed,inject,watch,onMounted,onBeforeUnmount,toRefs} from 'vue'
import {sensorRequest,SvgIcon} from '../workspace.js'
import CumulativeCloud from './CumulativeCloud.vue'
import {previewPoints} from './pcd.js'
import {collecting, useDevice} from '../stores/device.js'

const device=useDevice()
const motionInUse=ref(false)
const pointCount=ref(0),stale=ref(false)
const frame=shallowRef(null)
const standalone=inject('config').entry==='sensors'
const bench=inject('bench',{env:'real'})
const real=computed(()=>bench.env==='real')
const labels={offline:'未连接',idle:'就绪',starting:'正在启动',recording:'采集中',closing:'正在封包',
  processing:'FAST-LIO 建图中',ready:'等待同步',syncing:'同步中',retry:'同步暂停',synced:'已同步',failed:'采集异常'}
const ui=shallowReactive({pending:'', task:{}, error:''})
const busy=computed(()=>!!ui.pending&&ui.pending!=='status')
const active=computed(()=>collecting(ui.task.phase))
const canStart=computed(()=>(standalone||device.connected)&&['idle','synced','failed'].includes(ui.task.phase)&&!busy.value)
const size=n=>n==null?'—':(n/1048576).toFixed(1)+' MiB'
const waiting=computed(()=>ui.task.phase==='offline'&&ui.task.error?.includes('Orin'))
const disconnected=computed(()=>!standalone&&!device.connected&&['idle','offline'].includes(ui.task.phase))
const requests={start:'正在请求采集',stop:'正在请求结束',sync:'正在请求同步'}
const phaseLabel=computed(()=>busy.value?requests[ui.pending]:disconnected.value?'未连接':waiting.value?'Orin 未响应':
  device.connected&&ui.task.phase==='offline'?'采集不可用':labels[ui.task.phase]||'未连接')
const note=computed(()=>{
  const {phase,limit,error,warning}=ui.task
  if(disconnected.value)return '连接 AS2 后可采集'
  return ui.error||error||warning||({
    idle:'最长 '+(limit||120)+' 秒 · 结束后同步点云',
    recording:'结束采集后同步点云',
    ready:'移动结束后同步点云',
    processing:'正在融合点云与 IMU',
    retry:'检查无线连接后重新同步',
  }[phase]||'')
})
const rate=key=>{
  const n=ui.task[key],s=ui.task.seconds
  return s>0&&n!=null?(n/s).toFixed(1)+' Hz':'—'
}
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
      const {preview,track,seconds,limit,frames,imu}=ui.task
      ui.task={preview,track:data.preview?data.track:track,seconds,limit,frames,imu,...data}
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
  return ui.task.grid?.message||'生成栅格需要同次原始录包。'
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
  const stop=watch([()=>ui.task.preview,()=>JSON.stringify(ui.task.track)],([encoded],_,invalidate)=>{
    const xyz=previewPoints(encoded)
    if(!xyz){stale.value=true;return}
    pointCount.value=xyz.length/3
    stale.value=false
    frame.value={xyz,cameraInit:encoded.startsWith('pcl:'),track:ui.task.track}
    const timer=setTimeout(()=>stale.value=true,6500)
    invalidate(()=>clearTimeout(timer))
  },{immediate:true})
  cleanup(()=>{stop();frame.value=null;pointCount.value=0})
},{immediate:true,flush:'post'})
</script>

<template>
<section v-if="real" id="taskDesk">
  <CaptureStage>
    <CumulativeCloud :key="task.job" capture :frame="frame" :track="frame?.track">
      <span v-if="pointCount">{{ task.phase!=='recording'?'最后一次预览':stale?'等待更新':'回传中' }} · {{ pointCount.toLocaleString() }} 点</span>
    </CumulativeCloud>
    <div v-if="!pointCount" class="cloudIdle" role="status">
      <SvgIcon name="scan" :size="28"/>
      {{ task.preview?'点云预览不可用':task.phase==='recording'?'等待 Orin 回传首帧':task.phase==='synced'?'机载点云已保存':active||task.phase==='failed'?phaseLabel:'等待采集' }}
    </div>
  </CaptureStage>
  <aside>
    <div class="captureTask" :data-phase="task.phase">
      <div class="ws-heading"><h2>采集设置</h2><strong id="taskPhase" role="status" v-text="phaseLabel"></strong></div>
      <CaptureSource :locked="motionInUse||active||busy"/>
      <div v-if="task.phase!=='synced'" class="captureOutputs"><span>原始录包 <b>机载保留</b></span><span>建图 <b>FAST-LIO</b></span></div>
      <p v-if="note" id="taskNote" :class="{warning:ui.error||task.error||task.warning}" role="status" v-text="note"></p>
      <progress id="taskProgress" aria-label="机载点云同步进度" :hidden="task.phase!=='syncing'" :value="task.size&&task.received?task.received/task.size:0" max="1"></progress>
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
        <button id="taskSync" :hidden="task.phase!=='retry'" :disabled="busy" @click="send('sync')">重试同步</button>
        <a v-if="result?.plannable" id="taskPlan" :href="'./?replay=latest#map/plan/'+result.id">用于导航</a>
        <a v-if="task.phase==='synced'" :href="bench.links.offline+(recording?'/'+recording:'')">{{ recording?'重新建图':'离线建图' }}</a>
        <a v-if="standalone&&task.phase==='offline'" href="http://127.0.0.1:8765/sensors/">打开工作台</a>
        <a href="./?replay=latest#library">查看数据</a>
      </div>
    </div>
    <CaptureMotion v-if="!standalone" v-model:in-use="motionInUse" :locked="active||busy" @changed="send('status')"/>
  </aside>
  <div class="captureQuality" aria-label="采集时长与质量">
    <span>时长 <b id="taskTime">{{ task.seconds==null?'—':Math.floor(task.seconds)+' / '+(task.limit||120)+' s' }}</b></span>
    <span>点云帧数 <b id="taskFrames">{{ task.frames??'—' }}</b></span>
    <span>点云 <b>{{ rate('frames') }}</b></span>
    <span>IMU <b>{{ rate('imu') }}</b></span>
    <span v-if="task.points">地图点数 <b id="taskFree">{{ task.points.toLocaleString() }}</b></span>
    <span v-if="task.received!=null&&task.phase!=='synced'">已传输 <b>{{ size(task.received) }}</b></span>
    <span>数据量 <b id="taskSize">{{ size(task.size) }}</b></span>
  </div>
</section>
</template>

<style scoped>
.cloudIdle{align-content:center;gap:12px}
.cloudIdle svg{justify-self:center}
.captureTask #taskPhase{font-size:13px;color:var(--muted)}
.captureTask:is([data-phase=recording],[data-phase=synced]) #taskPhase{color:#087358}
#taskDesk .captureTask #taskNote.warning,.captureTask:is([data-phase=failed],[data-phase=retry]) #taskPhase{color:#a33f12}
#taskDesk #taskProgress{accent-color:var(--brand)}
.taskActions{gap:8px 16px}
.taskActions :is(#taskStart,#taskStop,#taskSync){min-height:36px}
.captureQuality,.captureOutputs{font-size:13px}
.captureQuality span{white-space:nowrap}
.captureQuality b{display:inline-block;min-width:4ch}
.captureResults{display:grid;grid-template-columns:1fr auto;gap:6px;margin:12px 0 4px;padding-top:12px;border-top:1px solid var(--edge)}
.captureResults dd{margin:0;text-align:right}
.captureResults a{color:var(--brand)}
.captureResults .captureNote{grid-column:1/-1;color:var(--muted);text-align:left;line-height:1.5}
</style>
