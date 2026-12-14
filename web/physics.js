import {body} from './twin.js'

const el=id=>document.getElementById(id)
const keys=['FR','FL','RR','RL'].flatMap(leg=>['hip','thigh','calf'].map(part=>leg+'_'+part+'_joint'))
const buttons=[...el('transport').querySelectorAll('button')]
const cells=[]
let drawnPose=null
for(const leg of ['右前','左前','右后','左后']){
  const row=el('jointFeedback').insertRow()
  row.insertCell().textContent=leg
  for(let i=0;i<3;i++)cells.push(row.insertCell())
}
const canvas=el('trace'),ctx=canvas.getContext('2d')
let last=null, trace=[], busy=false, seq=0, timer, persistentError='', display
el('poseTitle').textContent='AS2 · 物理仿真'
el('mode').textContent='MuJoCo'
el('homeView').textContent='视角复位'
try{display=body({physical:true})}
catch{el('robotMsg').textContent='WebGL 不可用，可查看右侧状态'}

function renderTrace(){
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
function controls(){
  const active=last?.valid,running=last?.status==='running'
  for(const b of buttons){
    const op=b.dataset.op
    b.hidden=op==='start'?!!active:!active
    b.disabled=busy||(running&&['step','resume','slow'].includes(op))||(!running&&op==='pause')
  }
}
function orientation([w,x,y,z]){
  const deg=v=>(v*180/Math.PI).toFixed(1)+'°'
  return '横滚 '+deg(Math.atan2(2*(w*x+y*z),1-2*(x*x+y*y)))+
    '　俯仰 '+deg(Math.asin(Math.max(-1,Math.min(1,2*(w*y-z*x)))))+
    '　偏航 '+deg(Math.atan2(2*(w*z+x*y),1-2*(y*y+z*z)))
}
const record=document.createElement('button')
record.textContent='开始录制';record.disabled=true
document.querySelector('.simModes').append(record)
let origin=null
const archive=await import('/archive.js').then(m=>m.recorder(record,stopRecord))
function stopRecord(){
  archive.stop();origin=null;record.textContent='开始录制'
}
record.onclick=()=>{
  if(origin!==null){stopRecord();return}
  archive.start('mujoco');origin=last.time;record.textContent='停止录制'
  saveFrame(last)
}
function saveFrame(s){
  const [w,x,y,z]=s.quaternion_wxyz
  const yaw=Math.atan2(2*(w*z+x*y),1-2*(y*y+z*z))
  archive.push({...s,truth:[...s.position_m.slice(0,2),yaw],angles:keys.map(k=>s.joints_rad[k]),elapsed:s.time-origin,phase:s.status},'mujoco')
}
function render(s,latency){
  const active=s.valid, running=s.status==='running'
  const changed=last?.instance!==s.instance||last?.frame!==s.frame||last?.valid!==active
  if(!active||last?.instance!==s.instance)trace=[]
  record.disabled=!active
  if(origin!==null){
    if(!active||last?.instance!==s.instance||s.time<origin)stopRecord()
    else if(changed)saveFrame(s)
  }
  last=s
  const phase=el('phase')
  phase.dataset.state=persistentError?'error':s.status
  phase.textContent=persistentError?'状态过期':active?(running?'运行中 · '+s.speed+'×':'已暂停'):'已停止'
  el('physicsNote').classList.toggle('warn',!!persistentError)
  el('physicsNote').textContent=persistentError
  el('rtt').textContent=active?latency.toFixed(0)+' ms':'—'
  if(!changed)return
  const motors=keys.map(k=>({q:s.joints_rad?.[k]}))
  // Suppress subpixel motion after impact. Telemetry and paused views stay exact.
  const pose=active?[...s.position_m,...s.quaternion_wxyz,...motors.map(m=>m.q)]:null
  if(!pose||!drawnPose||!running||pose.some((v,i)=>!Number.isFinite(v)||Math.abs(v-drawnPose[i])>=(i<7 ? .001 : .004))){
    display?.(s.quaternion_wxyz??null,active?motors:null,s.position_m)
    drawnPose=pose
  }
  cells.forEach((td,i)=>td.textContent=active&&Number.isFinite(motors[i].q)?(motors[i].q*180/Math.PI).toFixed(1):'—')
  el('angles').textContent=active?orientation(s.quaternion_wxyz):'无有效反馈'
  el('height').textContent=active?s.position_m[2].toFixed(3)+' m':'—'
  el('simTime').textContent=active?s.time.toFixed(3):'—'
  el('simFrame').textContent=active?'第 '+s.frame+' 帧':'—'
  el('touches').textContent=active?s.contacts:'—'
  el('dt').textContent=active?(s.step*1000).toFixed(1)+' ms':'—'
  el('runId').textContent=active?'实例  '+s.instance.slice(0,12)+'   ·   Z 轴向上':'MuJoCo · 本地物理进程'
  if(active){
    trace.push(s)
    trace=trace.filter(p=>p.time>=s.time-3).slice(-200)
  }
  renderTrace()
}
async function exchange(op=null){
  if(busy)return
  clearTimeout(timer)
  const my=++seq,start=performance.now()
  if(op){
    busy=true;controls();persistentError=''
    if(op==='start')el('phase').textContent='加载中…'
  }
  try{
    const res=await fetch(op?'/api/simulation':'/api/robot-state?source=mujoco',{
      method:op?'POST':'GET',signal:AbortSignal.timeout(op==='start'?24000:3000),
      body:op?JSON.stringify({op,instance:last?.instance}):undefined
    })
    const state=await res.json()
    if(my!==seq)return
    if(!res.ok)throw Error(state.error||'仿真请求失败')
    if(state.valid)persistentError=''
    render(state,performance.now()-start)
  }catch(error){
    if(my!==seq)return
    persistentError=error.message
    render({status:'stopped',valid:false},0)
  }finally{
    if(my===seq){
      busy=false;controls()
      timer=setTimeout(()=>exchange(),last?.status==='running'?33:550)
    }
  }
}
buttons.forEach(b=>b.onclick=()=>exchange(b.dataset.op))
exchange()
