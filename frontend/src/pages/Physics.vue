<script setup>
import SimulationRecorder from '../components/SimulationRecorder.vue'
import SimulationTabs from '../components/SimulationTabs.vue'
import {computed, shallowRef, ref, watch, onMounted, onBeforeUnmount, useTemplateRef} from 'vue'
import TwinPanel from '../components/TwinPanel.vue'

const plot=useTemplateRef('plot')
const twin=useTemplateRef('twin')
const keys=['FR','FL','RR','RL'].flatMap(leg=>['hip','thigh','calf'].map(part=>leg+'_'+part+'_joint'))
let drawnPose=null, trace=[]

function renderTrace(){
  const canvas=plot.value,ctx=canvas.getContext('2d')
  const {width:w,height:h}=canvas
  ctx.clearRect(0,0,w,h)
  ctx.strokeStyle='#dbe5ef';ctx.lineWidth=1
  for(let i=0;i<4;i++){ctx.beginPath();ctx.moveTo(0,10+i*40);ctx.lineTo(w,10+i*40);ctx.stroke()}
  if(!trace.length)return
  ctx.strokeStyle='#2561c8';ctx.lineWidth=3;ctx.beginPath()
  const start=Math.max(0,trace.at(-1).time-3)
  for(const s of trace)ctx.lineTo(w*(s.time-start)/3,h-8-s.position_m[2]*168)
  ctx.stroke()
}
function orientation([w,x,y,z]){
  const deg=v=>(v*180/Math.PI).toFixed(1)+'°'
  return '横滚 '+deg(Math.atan2(2*(w*x+y*z),1-2*(x*x+y*y)))+
    '　俯仰 '+deg(Math.asin(Math.max(-1,Math.min(1,2*(w*y-z*x)))))+
    '　偏航 '+deg(Math.atan2(2*(w*z+x*y),1-2*(y*y+z*z)))
}
function draw(s,motors){
  const active=s.valid, running=s.status==='running'
  // Suppress subpixel motion after impact. Telemetry and paused views stay exact.
  const pose=active?[...s.position_m,...s.quaternion_wxyz,...motors.map(m=>m.q)]:null
  if(!pose||!drawnPose||!running||pose.some((v,i)=>!Number.isFinite(v)||Math.abs(v-drawnPose[i])>=(i<7 ? .001 : .004))){
    twin.value?.update(s.quaternion_wxyz??null,active?motors:null,s.position_m)
    drawnPose=pose
  }
  if(active){
    trace.push(s)
    trace=trace.filter(p=>p.time>=s.time-3).slice(-200)
  }
  renderTrace()
}
const frame=shallowRef({}), latency=ref(0), error=ref(''), pending=ref(null)
const active=computed(()=>frame.value.valid)
const running=computed(()=>frame.value.status==='running')
const motors=computed(()=>keys.map(k=>({q:frame.value.joints_rad?.[k]})))
const snapshot=computed(()=>{
  const s=frame.value
  if(!s.valid)return s
  const [w,x,y,z]=s.quaternion_wxyz
  const yaw=Math.atan2(2*(w*z+x*y),1-2*(y*y+z*z))
  return {...s,truth:[...s.position_m.slice(0,2),yaw],angles:motors.value.map(m=>m.q),phase:s.status}
})
const phase=computed(()=>error.value?'状态过期':pending.value==='start'?'加载中…':
  !active.value?'已停止':running.value?'运行中 · '+frame.value.speed+'×':'已暂停')

const disabled=op=>!!pending.value||(running.value?['step','resume','slow'].includes(op):op==='pause')
function joint(i){
  const q=motors.value[i].q
  return active.value&&Number.isFinite(q)?(q*180/Math.PI).toFixed(1):'—'
}
watch(frame,(s,last)=>{
  if(last.instance===s.instance&&last.frame===s.frame&&last.valid===s.valid)return
  if(!s.valid||last.instance!==s.instance)trace=[]
  draw(s,motors.value)
})

let timer, request
async function exchange(op=null){
  if(pending.value)return
  clearTimeout(timer)
  request?.abort()
  const current=request=new AbortController(), start=performance.now()
  pending.value=op
  if(op)error.value=''
  try{
    const res=await fetch(op?'/api/simulation':'/api/robot-state?source=mujoco',{
      method:op?'POST':'GET',headers:op?{'Content-Type':'application/json'}:undefined,
      signal:AbortSignal.any([current.signal,AbortSignal.timeout(op==='start'?24000:3000)]),
      body:op?JSON.stringify({op,instance:frame.value.instance}):undefined
    })
    const state=await res.json()
    if(current.signal.aborted)return
    if(!res.ok)throw Error(state.error||'仿真请求失败')
    if(state.valid)error.value=''
    latency.value=performance.now()-start
    frame.value=state
  }catch(e){
    if(current.signal.aborted)return
    error.value=e.message
    frame.value={status:'stopped',valid:false}
  }finally{
    if(!current.signal.aborted){
      pending.value=null
      timer=setTimeout(()=>exchange(),running.value?33:550)
    }
  }
}
onMounted(()=>exchange())
onBeforeUnmount(()=>{
  clearTimeout(timer)
  request?.abort()
})
</script>

<template>
  <div class="simModes">
    <SimulationTabs physics/>
    <a class="sample-link" title="点云示例" aria-label="点云示例" href="/pointcloud"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 8V4h4m10 0h4v4M3 16v4h4m10 0h4v-4M8 9h.01m4-2h.01m4 3h.01m-7 5h.01m5 1h.01m-2-4h.01"/></svg><span>点云示例</span></a>
    <SimulationRecorder mode="mujoco" :frame="snapshot" :available="active"/>
  </div>
  <div class="experiment">
    <section class="experiment-view">
      <TwinPanel home-label="视角复位" title="AS2 · 物理仿真" mode="MuJoCo" ref="twin" physical
        :angles="active?orientation(frame.quaternion_wxyz):'无有效反馈'" />
      <div class="transport" id="transport">
        <button data-op="start" :hidden="!!active" :disabled="disabled('start')" @click="exchange('start')" class="go">加载模型</button>
        <button data-op="resume" :hidden="!active" :disabled="disabled('resume')" @click="exchange('resume')" class="go">运行</button>
        <button data-op="slow" :hidden="!active" :disabled="disabled('slow')" @click="exchange('slow')">慢放 0.2×</button>
        <button data-op="pause" :hidden="!active" :disabled="disabled('pause')" @click="exchange('pause')">暂停</button>
        <button data-op="step" :hidden="!active" :disabled="disabled('step')" @click="exchange('step')">单步</button>
        <button data-op="reset" :hidden="!active" :disabled="disabled('reset')" @click="exchange('reset')">重置</button>
        <button data-op="stop" :hidden="!active" :disabled="disabled('stop')" @click="exchange('stop')">停止</button>
      </div>
    </section>
    <section class="instrument">
      <div class="bar"><h2>无驱动落地</h2><span id="phase" :data-state="error?'error':frame.status" role="status" v-text="phase"></span></div>
      <div class="clockline"><div>仿真时间 <b id="simTime" v-text="active?frame.time.toFixed(3):'—'"></b> 秒</div><span id="simFrame" v-text="active?'第 '+frame.frame+' 帧':'—'"></span></div>
      <dl class="readings">
        <div><dt>机身高度</dt><dd id="height" v-text="active?frame.position_m[2].toFixed(3)+' m':'—'"></dd></div>
        <div><dt>接触点</dt><dd id="touches" v-text="active?frame.contacts:'—'"></dd></div>
        <div><dt>时间步长</dt><dd id="dt" v-text="active?(frame.step*1000).toFixed(1)+' ms':'—'"></dd></div>
        <div><dt>状态往返</dt><dd id="rtt" v-text="active?latency.toFixed(0)+' ms':'—'"></dd></div>
      </dl>
      <div class="trace"><span>高度变化 · m</span><canvas ref="plot" id="trace" width="520" height="136"></canvas></div>
      <table aria-label="仿真关节反馈，单位度"><thead><tr><th>关节 °</th><th>髋</th><th>大腿</th><th>小腿</th></tr></thead><tbody id="jointFeedback">
        <tr v-for="(leg,i) in ['右前','左前','右后','左后']" :key="leg">
          <td v-text="leg"></td><td v-for="j in 3" :key="j" v-text="joint(i*3+j-1)"></td>
        </tr>
      </tbody></table>
      <div class="run-id" id="runId" v-text="active?'实例  '+frame.instance.slice(0,12)+'   ·   Z 轴向上':'MuJoCo · 本地物理进程'"></div>
    </section>
  </div>
  <div id="physicsNote" :class="{warn:!!error}" role="status" v-text="error"></div>
</template>
