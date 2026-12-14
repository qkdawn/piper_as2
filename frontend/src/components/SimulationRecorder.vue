<script setup>
import {computed, onBeforeUnmount, ref, shallowRef, watch} from 'vue'
import {useEventListener, useTimeoutFn} from '@vueuse/core'

const props=defineProps({
  mode:{type:String,required:true},
  frame:{type:Object,required:true},
  available:Boolean,
})
const emit=defineEmits(['sample'])
const session=shallowRef(null)
const active=computed(()=>!!session.value)
const full=ref(false)
const duration=ref(0)
const message=ref('')
const banner=useTimeoutFn(()=>{message.value=''},3500,{immediate:false})
const labels={running:'开始导航',arrived:'到达目标',blocked:'路径受阻',paused:'暂停',planning:'规划路径',manual:'手动控制'}
let closed=false

function notify(text){
  if(closed)return
  message.value=text
  banner.start()
}

// Serialize writes per recording. Never block the telemetry or control loops on storage.
function flush(s,finish=false){
  const body=JSON.stringify({id:s.id,mode:s.mode,frames:s.batch,start:!s.started,full:s.full,finish})
  s.started=true
  s.batch=[]
  s.size=0
  s.pending++
  s.chain=s.chain.then(async()=>{
    if(s.failed)return
    const result=await fetch('/api/archive',{
      method:'POST',headers:{'Content-Type':'application/json'},body,
      signal:AbortSignal.timeout(15000),keepalive:finish&&new Blob([body]).size<60000,
    })
    if(!result.ok)throw Error((await result.json()).error||'保存失败')
    if(finish&&!s.interrupted)notify('仿真记录已保存')
  }).catch(error=>{
    s.failed=true
    if(session.value===s)session.value=null
    notify('仿真记录保存失败，已写入的片段会保留。'+error.message)
  }).finally(()=>s.pending--)
}
function stop(){
  const s=session.value
  if(!s)return
  session.value=null
  if(s.started)flush(s,true)
}
function start(){
  session.value={
    id:'sim-'+crypto.randomUUID().replaceAll('-',''),mode:props.mode,full:full.value,
    batch:[],size:0,pending:0,chain:Promise.resolve(),
  }
  duration.value=0
  append(props.frame)
}
function append(frame){
  const s=session.value
  if(!s)return
  const physics=props.mode==='mujoco'
  const run=physics?frame.instance:frame.run
  const time=physics?frame.time:frame.t
  if(!(physics?frame.valid:frame.active)||s.started&&(s.run!==run||time<s.time))return stop()
  if(!frame.truth||!Number.isFinite(time)||s.started&&s.frame===frame.frame)return
  if(s.pending>=6){
    s.interrupted=true
    stop()
    notify('存储速度不足，已结束录制')
    return
  }
  if(s.mode!==props.mode&&s.batch.length)flush(s)
  s.origin??=time
  duration.value=time-s.origin
  const {local,global,cloud,map,...snapshot}=frame
  snapshot.elapsed=duration.value
  snapshot.event=!s.started?'开始实验':s.mode!==props.mode?'切换模式':
    frame.collision&&!s.collision?'发生碰撞':frame.replans>s.replans?'重新规划':
    frame.phase!==s.phase?(physics&&frame.phase==='running'?'开始运行':labels[frame.phase]||''):''
  if(!s.started)snapshot.map=map
  if(!physics)emit('sample',snapshot,!s.started)
  const record=s.full?{...snapshot,local,global,cloud}:snapshot
  Object.assign(s,{run,time,mode:props.mode,frame:frame.frame,phase:frame.phase,
    collision:frame.collision,replans:frame.replans})
  s.batch.push(record)
  s.size+=JSON.stringify(record).length
  if(!s.started||s.batch.length>=6||s.size>500000)flush(s)
}

watch(()=>props.frame,append)
useEventListener(window,'pagehide',stop)
onBeforeUnmount(()=>{closed=true;stop()})
defineExpose({active,stop})
</script>

<template>
  <select v-model="full" :disabled="active" aria-label="录制内容">
    <option :value="false">标准录制</option>
    <option :value="true">完整录制</option>
  </select>
  <button id="capture" :class="{on:active}" :disabled="!active&&!available" @click="active?stop():start()"
          title="结束后保存到数据中心">
    <span id="captureLabel">{{ !active?'开始录制':mode==='mujoco'?'停止录制':'结束录制 · '+duration.toFixed(1)+' s' }}</span>
  </button>
  <Teleport to="body"><div v-if="message" class="archiveTip" role="status">{{message}}</div></Teleport>
</template>

<style scoped>
.archiveTip{position:fixed;top:65px;right:20px;z-index:200;padding:10px 16px;background:#112946;color:white;border-radius:8px}
@media(max-width:700px){
  select{font-size:12px;padding:4px;min-width:0}
  #capture{font-variant-numeric:tabular-nums}
}
</style>
