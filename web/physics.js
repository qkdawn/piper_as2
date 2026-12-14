import {body} from './twin.js'

const el=id=>document.getElementById(id)
document.querySelector('.platform-head h1').textContent='仿真实验'
const keys=['FR','FL','RR','RL'].flatMap(leg=>['hip','thigh','calf'].map(part=>leg+'_'+part+'_joint'))
const {createApp,computed,shallowRef,ref,watch,onMounted,onUnmounted}=Vue
let drawnPose=null, trace=[], display

function renderTrace(){
  const canvas=el('trace'),ctx=canvas.getContext('2d')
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
    display?.(s.quaternion_wxyz??null,active?motors:null,s.position_m)
    drawnPose=pose
  }
  if(active){
    trace.push(s)
    trace=trace.filter(p=>p.time>=s.time-3).slice(-200)
  }
  renderTrace()
}
function setup(){
  const frame=shallowRef({}), latency=ref(0), error=ref(''), pending=ref(null)
  const active=computed(()=>frame.value.valid)
  const running=computed(()=>frame.value.status==='running')
  const motors=computed(()=>keys.map(k=>({q:frame.value.joints_rad?.[k]})))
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
    el('angles').textContent=s.valid?orientation(s.quaternion_wxyz):'无有效反馈'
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
        method:op?'POST':'GET',signal:AbortSignal.any([current.signal,AbortSignal.timeout(op==='start'?24000:3000)]),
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
  onMounted(()=>{
    el('poseTitle').textContent='AS2 · 物理仿真'
    el('mode').textContent='MuJoCo'
    el('homeView').textContent='视角复位'
    try{display=body({physical:true})}
    catch{el('robotMsg').textContent='WebGL 不可用，可查看右侧状态'}
    exchange()
  })
  onUnmounted(()=>{clearTimeout(timer);request?.abort()})

  return {frame,active,latency,error,phase,disabled,exchange,joint}
}
const app=createApp({setup,render:AS2Views.physics})
app.mount('.main')
window.addEventListener('pagehide',e=>{if(!e.persisted)app.unmount()})
