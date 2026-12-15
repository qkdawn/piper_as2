<script setup>
import SimulationRecorder from '../components/SimulationRecorder.vue'
import SimulationTabs from '../components/SimulationTabs.vue'
import {computed, shallowReactive, watch, watchEffect, onMounted, onBeforeUnmount, useTemplateRef} from 'vue'
import {useRouter, useRoute} from 'vue-router'
import {sample,posture} from '../renderers/gait.js'
import {useTeleop} from '../composables/useTeleop.js'
import {chart} from '../renderers/map.js'

const {standalone=false}=defineProps({standalone:Boolean})
const router=standalone?null:useRouter()
const route=standalone?null:useRoute()
const dashboard=standalone?'http://127.0.0.1:8765':''
const recorder=useTemplateRef('recorder')
const mapCanvas=useTemplateRef('mapCanvas')
const stage=useTemplateRef('stage')
const inset=useTemplateRef('inset')
const patrolList=useTemplateRef('patrolList')
const feedbackButton=useTemplateRef('feedbackButton')
const options=shallowReactive({showGlobal:true,showLocal:false,showTrail:true,showCloud:false,showLaser:true})
function panels(ui,signal){
  document.addEventListener('pointerdown',e=>{
    if(!e.target.closest('#feedback,#showFeedback'))ui.feedback=false
    if(!e.target.closest('#layerMenu,#layers'))ui.layers=false
  },{signal})
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape')ui.feedback=ui.layers=false
  },{signal})
}
const directions=[
  ['Q','左转','M4 4v6h6M4 10a8 8 0 1 1 2 8'],
  ['W','前进','M12 20V4m-7 7 7-7 7 7'],
  ['E','右转','M20 4v6h-6m6 0a8 8 0 1 0-2 8'],
  ['A','左移','M20 12H4l7-7M4 12l7 7'],
  ['S','后退','M12 4v16m7-7-7 7-7-7'],
  ['D','右移','M4 12h16l-7-7m7 7-7 7'],
]
const n=(v,k=2)=>Number.isFinite(v)?v.toFixed(k):'—'
const deg=h=>Math.round(Math.atan2(Math.sin(h),Math.cos(h))*180/Math.PI)
const phases={manual:'遥操作',offline:'待启动',boot:'启动中',mapping:'建图中',localizing:'定位中',ready:'待命',planning:'规划中',
  preview:'已规划',starting:'启动跟踪',running:'导航中',braking:'制动中',arrived:'已到达',blocked:'未通过',
  paused:'已暂停',stopping:'关闭中',error:'运行异常'}
// Frames and clips contain large grids. Observe replacement, never proxy their samples.
const session=shallowReactive({live:{},shown:{},pending:null,busy:false,failed:false,restarting:false,notice:''})
const playback=shallowReactive({recording:null,playing:false,cursor:0,replaying:false,navStart:0,clip:[],demo:null})
const maxStops=16
const ui=shallowReactive({manual:!standalone&&route.path!=='/lab'&&route.hash!=='#nav',
  patrol:false,stops:[],
  tool:'pick',cursor:'map · m',pace:6,gait:'trot',lens:'follow',
  space:false,world:null,modelHint:'加载 AS2 模型…',preset:'5,0,90',yaw:90,feedback:false,layers:false,selected:[5,0,Math.PI/2]})
const xy=p=>'X '+n(p[0])+'　Y '+n(p[1])+' m'
let watchToken=null,polling=false,since=0,recordingId=null,latestFrame=''
const lifetime=new AbortController()
const {signal}=lifetime
panels(ui,signal)
let mapper
const inflight=computed(()=>['boot','mapping','localizing','planning','starting','braking','stopping'].includes(session.live.phase))
// A patrol preview belongs to the entire ordered set, including headings.
function matchesTask(s){
  const same=(a,b)=>b&&a.every((v,i)=>Math.abs(v-b[i])<1e-5)
  if(!ui.patrol)return !s.waypoints?.length&&same(ui.selected,s.goal)
  return ui.stops.length>=2&&ui.stops.length===s.waypoints?.length&&ui.stops.every((p,i)=>
    (p[2]===null)===!!s.auto_yaw?.[i]&&same(p[2]===null?p.slice(0,2):p,s.waypoints[i]))
}
function restoreTask(s){
  ui.patrol=!!s.waypoints?.length
  if(ui.patrol)ui.stops=s.waypoints.map((p,i)=>s.auto_yaw?.[i]?[p[0],p[1],null]:p)
  else if(s.goal){ui.selected=s.goal;ui.preset='custom'}
}
const movable=computed(()=>!session.restarting&&session.live.active&&!session.failed&&!playback.replaying&&!['boot','mapping','localizing','stopping','error'].includes(session.live.phase))

function switchMode(value){
  ui.manual=ui.space=value
  // /lab aliases /simulation, so the router would otherwise skip the mode change.
  if(route?.path==='/lab'&&value)router.replace({path:'/simulation',query:route.query,force:true})
  else if(route?.path==='/simulation'){
    const hash=value?'':'#nav'
    if(route.hash!==hash)router.replace({path:route.path,query:route.query,hash})
  }
}
if(route)watch(()=>route.fullPath,()=>{
  if(route.name!=='navigation'||route.query.mode==='mujoco')return
  if(route.path==='/lab'||route.hash==='#nav') {
    if(ui.manual)auto()
  } else if(!ui.manual)manual()
})
function brake(){
  session.pending=null
  if(movable.value)act(()=>send('pause'))
}
function manual(){
  session.pending=null
  if(!ui.manual&&movable.value&&['running','starting','planning','preview'].includes(session.live.phase))brake()
  switchMode(true)
}
function auto(){controls.clear();switchMode(false)}
function experiment(){
  controls.clear()
  if(movable.value)brake()
}
function restart(){
  controls.clear()
  session.pending=null
  finishCapture()
  act(async()=>{session.restarting=await send('shutdown')})
}
function finishCapture(){recorder.value?.stop()}
function remember(frame,first){
  if(first)playback.clip=[]
  playback.clip.push({...frame,map:playback.clip[0]?.map||frame.map})
  if(playback.clip.length>1800)playback.clip.shift()
}
function closeFeedback(){ui.feedback=false;feedbackButton.value.focus()}
const phaseMessage=computed(()=>{
  if(session.notice)return session.notice
  if(session.restarting)return '正在重置实验场并重新定位…'
  if(playback.replaying)return ''
  if(!ui.manual&&stale.value)return '目标已变化，请重新预览路径。'
  if(session.live.note)return session.live.note
  if(ui.manual&&movable.value)return session.live.down?'已趴下':''
  if(session.pending&&session.live.phase==='offline')return '正在启动本机仿真…'
  if(session.live.phase==='boot')return `正在启动 ROS 2 和 MuJoCo · ${Math.floor(session.live.age||0)} 秒`
  return ''
})
const live=computed(()=>session.live)
const running=computed(()=>live.value.phase==='running')
const lock=computed(()=>session.busy||!live.value.phase)
const goalLocked=computed(()=>playback.replaying||running.value||!!session.pending||inflight.value||lock.value||session.restarting)
const boxLocked=computed(()=>ui.manual||lock.value||!live.value.active||inflight.value||playback.replaying||live.value.phase==='arrived')
const planLocked=computed(()=>goalLocked.value||session.failed||live.value.phase==='manual'||ui.patrol&&ui.stops.length<2)
const resumable=computed(()=>['preview','paused'].includes(live.value.phase)&&matchesTask(live.value))
const stale=computed(()=>['preview','paused'].includes(live.value.phase)&&!!live.value.goal&&!resumable.value)
const goLocked=computed(()=>running.value?lock.value||playback.replaying:
  planLocked.value||stale.value||ui.patrol&&!resumable.value)
const goLabel=computed(()=>{
  if(running.value)return '暂停'
  const task=patrol.value?'巡检':'导航'
  if(resumable.value&&live.value.phase==='paused')return '继续'+task
  return (patrol.value||resumable.value?'开始':'运行')+task
})
const canReplayClip=computed(()=>!recorder.value?.active&&!playback.replaying&&playback.clip.length&&
  (!live.value.active||['ready','paused','arrived','blocked'].includes(live.value.phase)))
const ended=computed(()=>!playback.playing&&playback.cursor===playback.recording?.length-1)
const source=computed(()=>{
  if(session.failed)return '连接中断'
  if(playback.replaying)return (playback.recording===playback.clip?'本次回放':'实录回放')+' · '+(playback.playing?'播放中':ended.value?'已结束':'已暂停')
  if(session.live.active)return session.live.phase==='mapping'?'实时建图':'实时仿真'
  return session.live.map?'已保存的地图':'待建图'
})
const metricsVisible=computed(()=>playback.replaying||session.live.active&&session.live.phase!=='boot')
const current=computed(()=>{
  if(playback.replaying)return playback.recording[playback.cursor]
  const s=session.shown
  if(ui.manual||matchesTask(s))return s
  return {...s,path:[],arc:[],waypoint_index:null,completed:0,route_ids:[]}
})
const phaseLabel=computed(()=>{
  const phase=current.value.phase
  if(!ui.manual&&!playback.replaying&&stale.value&&phase==='preview')return '待预览'
  return (playback.replaying?'回放 · ':'')+(phases[phase]||'—')
})
const patrol=computed(()=>playback.replaying?!!current.value.waypoints?.length:ui.patrol)
const stops=computed(()=>{
  const s=current.value
  if(playback.replaying)return s.waypoints||[]
  if(!ui.patrol||!matchesTask(s)||!['preview','starting','running','paused','braking','arrived'].includes(s.phase))return ui.stops
  return s.waypoints
})
function automatic(i){
  return playback.replaying?current.value.auto_yaw?.[i]:ui.stops[i]?.[2]===null
}
const activeStop=computed(()=>current.value.waypoint_index??-1)
const completed=computed(()=>current.value.completed||0)
watch([()=>stops.value.length,activeStop],([count,index],[prev])=>{
  const list=patrolList.value
  if(!list)return
  if(index>=0)list.children[index]?.scrollIntoView({block:'nearest'})
  else if(count>prev)list.scrollTop=list.scrollHeight
},{flush:'post'})
const length=computed(()=>current.value.path?.reduce((sum,q,i,list)=>
  i?sum+Math.hypot(q[0]-list[i-1][0],q[1]-list[i-1][1]):0,0))
const goal=computed(()=>{
  const s=current.value
  if(s.phase==='mapping'||ui.manual&&!playback.replaying)return null
  if(patrol.value)return stops.value[Math.max(0,activeStop.value)]||null
  return playback.replaying?s.goal||(playback.recording===playback.clip?null:[5,0,Math.PI/2]):ui.selected
})
watch([current,goal,()=>ui.space,()=>ui.world,stops,patrol,goalLocked],([s,target,space,scene],[prev,oldGoal,oldSpace,oldScene])=>{
  if(!s.phase)return
  const swap=scene&&(scene!==oldScene||space!==oldSpace||!prev?.phase)
  if(swap){
    stage.value.prepend(space?scene.canvas:mapCanvas.value)
    inset.value.prepend(space?mapCanvas.value:scene.canvas)
    scene.toggle()
    ui.layers=false
  }
  mapper.update(s,target,patrol.value&&target?stops.value:[],!ui.manual&&!goalLocked.value)
  scene?.update(s,target,swap||target!==oldGoal&&!playback.replaying||playback.replaying&&!playback.playing)
},{flush:'post'})
function fail(msg){session.notice=msg;session.pending=null}
async function send(op,params={}){
  if(session.busy||signal.aborted)return false
  session.busy=true
  try{
    const result=await fetch('/api/control',{method:'POST',headers:{'Content-Type':'application/json'},
      signal:AbortSignal.any([signal,AbortSignal.timeout(2500)]),body:JSON.stringify({op,run:session.live.run,revision:session.live.revision,
        sent_ms:Date.now(),...params})})
    const data=await result.json()
    if(!result.ok)throw Error(data.error||'操作被拒绝')
    if(data.revision!=null)session.live.revision=data.revision
    if(op!=='crate')watchToken=data.watch??null
    if(watchToken)poll()
    return true
  }catch(e){fail(e.message);return false}
  finally{session.busy=false}
}
let queue=Promise.resolve()
function act(task){
  queue=queue.then(async()=>{
    while(session.busy&&!signal.aborted)await new Promise(r=>setTimeout(r,15))
    if(signal.aborted)return
    session.notice=''
    await task()
  }).catch(e=>fail(e.message))
}
function plan(execute){
  if(execute?goLocked.value:planLocked.value)return
  leave()
  const pose=([x,y,a])=>({x,y,yaw:a===null?null:deg(a)})
  const target=ui.patrol?{waypoints:ui.stops.map(pose)}:pose(ui.selected)
  act(async()=>{
    if(execute&&resumable.value)await send(session.live.phase==='preview'?'go':'resume')
    else if(execute&&(ui.patrol||stale.value))fail('请重新预览路径')
    else if(!session.live.active){
      if(!await send('launch'))return
      session.pending={step:'launch',execute,target,start:performance.now()}
    }else await submit(target,execute)
  })
}
async function submit(target,execute){
  session.pending=null
  if(await send(target.waypoints?'patrol':'plan',target)&&execute)
    session.pending={step:'preview',start:performance.now()}
}
function advance(){
  if(!session.pending||session.busy)return
  if(session.live.phase==='error'||performance.now()-session.pending.start>180000){
    fail('任务未启动，请检查仿真环境状态');return
  }
  if(session.pending.step==='launch'&&session.live.phase==='ready')submit(session.pending.target,session.pending.execute)
  else if(session.pending.step==='preview'){
    if(session.live.phase==='preview'&&resumable.value){
      session.pending=null;send('go')
    }else if(session.live.phase==='blocked')session.pending=null
  }
}
async function poll(){
  if(polling)return
  polling=true
  try{
    const headers=watchToken?{'X-Simulation-Watch':watchToken}:{}
    const r=await fetch('/api/state',{headers,signal:AbortSignal.any([signal,AbortSignal.timeout(2400)])})
    if(!r.ok)throw Error('状态读取失败')
    const next=await r.json()
    if(signal.aborted)return
    if(next.revision<session.live.revision)return
    if(next.active&&next.goal&&(!session.live.phase||next.phase==='running'&&!matchesTask(next)))restoreTask(next)
    if(!session.live.phase&&next.active&&next.phase==='running')switchMode(false)
    if(!session.live.phase&&next.gait)ui.gait=next.gait
    if(recorder.value?.active)sample(next,session.live)
    session.live=next
    if(session.restarting&&!session.live.active&&!session.busy){
      session.restarting=false
      ui.selected=[5,0,Math.PI/2];ui.preset='5,0,90'
      ui.stops=[]
      await send('launch')
    }
    if(!session.live.active||['arrived','blocked','error'].includes(session.live.phase))watchToken=null
    if(session.live.phase==='mapping'||(recordingId&&session.live.id&&session.live.id!==recordingId)){
      if(playback.replaying)leave()
      playback.demo=null;recordingId=null
    }
    session.failed=session.live.active&&session.live.phase!=='boot'&&session.live.phase!=='stopping'&&session.live.age>4
    if(session.failed){fail('仿真反馈已过期');return}
    if(session.live.active&&playback.replaying&&(playback.recording!==playback.clip||!['ready','paused','arrived','blocked'].includes(session.live.phase)))leave()
    if(!playback.replaying){
      const key=[next.run,next.revision,next.frame,next.phase,next.note,next.waypoint_index,next.completed].join('/')
      if(key!==latestFrame){
        latestFrame=key
        sample(session.live,session.shown)
        session.shown=session.live
      }
      advance()
    }
  }catch(e){session.failed=true;fail('服务已断开，请检查本机导航进程')}
  finally{polling=false}
}
function setPatrol(enabled){
  if(goalLocked.value)return
  session.notice=''
  ui.patrol=enabled
  ui.tool='pick'
}
function editStops(points){
  if(goalLocked.value)return
  if(points.length>maxStops){fail('一次巡检最多添加 '+maxStops+' 站');return}
  session.notice=''
  ui.stops=points
  ui.tool='pick'
}
function moveStop(index,offset){
  const points=[...ui.stops]
  const [point]=points.splice(index,1)
  points.splice(index+offset,0,point)
  editStops(points)
}
function point(goal){
  if(ui.manual||playback.replaying||goalLocked.value||!session.shown.map)return
  const [x,y]=goal,g=session.shown.map
  const i=Math.floor((x-g.x)/g.res),j=Math.floor((y-g.y)/g.res)
  if(i<0||j<0||i>=g.w||j>=g.h||atob(g.cells).charCodeAt(j*g.w+i)>24){
    fail('请在地图空闲区域选点');return
  }
  leave();session.notice=''
  const pose=[x,y,goal[2]===null?null:deg(goal[2])*Math.PI/180]
  if(ui.patrol){editStops([...ui.stops,pose]);return}
  ui.selected=pose
  ui.preset='custom'
}
function obstacle([x,y]){
  if(!boxLocked.value)act(()=>send('crate',{x,y}))
}
function leave(){
  playback.playing=playback.replaying=false
  if(session.live.phase){sample(session.live,session.shown);session.shown=session.live}
}
function replay(frames,start){
  if(!frames||session.live.active&&frames!==playback.clip)return
  session.notice=''
  if(frames===playback.clip&&frames[0].elapsed){
    const offset=frames[0].elapsed
    for(const frame of frames)frame.elapsed-=offset
  }
  playback.recording=frames
  playback.navStart=start
  if(playback.recording!==playback.clip){ui.selected=[5,0,Math.PI/2];ui.preset='5,0,90'}
  playback.replaying=true
  seek(playback.navStart,true)
}
function seek(index,play){
  playback.cursor=index
  since=performance.now()-playback.recording[playback.cursor].elapsed*1000
  playback.playing=play
}
function step(){
  const t=(performance.now()-since)/1000
  while(playback.cursor<playback.recording.length-1&&playback.recording[playback.cursor+1].elapsed<=t)playback.cursor++
  if(playback.cursor===playback.recording.length-1)playback.playing=false
}
watchEffect(cleanup=>{
  if(playback.replaying&&playback.playing){
    const timer=setInterval(step,48)
    cleanup(()=>clearInterval(timer))
  }
})
function shutdown(){
  controls.clear();finishCapture();leave()
  session.pending=null
  act(()=>send(session.live.active?'shutdown':'launch'))
}
function cancel(){session.pending=null;if(session.live.goal)act(()=>send('cancel'))}
function rebuild(){leave();act(()=>send('rebuild'))}
function chooseGoal(e){
  ui.preset=e.target.value
  leave();session.notice=''
  if(e.target.value!=='custom'){
    const [x,y,a]=e.target.value.split(',').map(Number)
    ui.selected=[x,y,a*Math.PI/180]
  }
}
// Keep draft input independent from incoming 10 Hz telemetry.
watch(()=>ui.selected,goal=>ui.yaw=deg(goal[2]))
function changeYaw(e){
  leave();const a=e.target.valueAsNumber
  if(!Number.isFinite(a)||Math.abs(a)>180){ui.yaw=deg(ui.selected[2]);fail('朝向范围 −180° 到 180°');return}
  ui.selected=[ui.selected[0],ui.selected[1],Math.round(a)*Math.PI/180]
}
ui.space=ui.manual
const controls=useTeleop({ui,
  available:()=>movable.value,act,signal,
  drive:params=>send('drive',params),
  takeover(){
    session.pending=null;session.notice=''
    if(!ui.manual)switchMode(true)
  },
  stop:brake
})
watch(()=>ui.lens,()=>ui.world?.draw())
let timer
onMounted(async()=>{
  mapper=chart(mapCanvas.value,ui,options,point,obstacle)
  import('../renderers/world.js').then(m=>m.world(signal,ui,inset.value,stage.value)).then(w=>{
    if(signal.aborted)w.dispose()
    else ui.world=w
  }).catch(()=>{ui.modelHint='三维模型不可用，二维地图仍可操作'})
  await poll()
  if(signal.aborted)return
  timer=setInterval(poll,100)
  if(session.live.replay_available===false)return
  try{
    const response=await fetch('/api/replay',{signal})
    if(!response.ok)return
    const doc=await response.json()
    function expand(frames,layers,offset){
      let start
      return frames.map(f=>{
        for(const k of ['map','local','global'])if(f[k])layers[k]=f[k]
        if(!layers.map)return null
        start??=f.t
        return {...layers,...f,elapsed:offset+f.t-start}
      }).filter(Boolean)
    }
    const survey=expand(doc.survey||[],{},0)
    const nav=expand(doc.frames,session.live.id===doc.id?{map:session.live.map}:{},survey.length?survey.at(-1).elapsed+.4:0)
    recordingId=doc.id
    playback.demo=nav.length?[...survey,...nav]:null
    playback.demo?.forEach((s,i)=>sample(s,playback.demo[i-1]))
  }catch(e){if(!signal.aborted)console.error(e.message)}
})
onBeforeUnmount(()=>{
  if(watchToken||controls.keys.size){
    const {run,revision}=session.live
    fetch('/api/control',{method:'POST',headers:{'Content-Type':'application/json'},keepalive:true,
      body:JSON.stringify({op:'pause',run,revision,sent_ms:Date.now()})}).catch(()=>{})
  }
  clearInterval(timer)
  lifetime.abort()
  ui.world?.dispose()
})

const space=computed(()=>ui.space&&!!ui.world)
const metrics=computed(()=>readings(current.value))
const feedback=computed(()=>joints(current.value))
function readings(s){
  return [
    ['speed','线速度 · m/s',n(s.speed)],['spin','角速度 · rad/s',n(s.yaw_rate)],
    ['travel','行程 · m',n(s.travel)],['sigma','定位 σ · cm',s.uncertainty==null?'—':n(s.uncertainty*100,1)],
    ['contacts','碰撞接触',s.contacts??'—'],['clock','仿真时间 · s',n(s.t,1)]
  ]
}

function joints(s){
  if(!s.motion)return {sensor:'',legs:{}}
  const {joints,height}=posture(s)
  const ranges=s.scan?.filter(v=>v>0)||[]
  const distance=ranges.length?n(Math.min(...ranges)):'—'
  const legs={}
  for(const [i,leg] of ['右前','左前','右后','左后'].entries()){
    legs[leg]=joints.slice(i*3,i*3+3).map(v=>n(v*180/Math.PI,1)+'°').join(' / ')
  }
  return {legs,sensor:'髋 / 大腿 / 小腿　腿部高度 '+n(height*100,1)+' cm　最近激光 '+distance+' m'}
}
</script>

<template>
  <div class="simDesk">
    <Teleport defer to="#simActions">
    <div class="simActions">
      <button id="restart" :hidden="!live.active||playback.replaying" :disabled="lock||session.restarting||inflight" @click="restart"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M3 4v6h6M3 10a9 9 0 1 1 2 8"/></svg>重置场景</button>
      <SimulationRecorder ref="recorder" :mode="ui.manual?'manual':'auto'" :frame="live"
                          :available="movable&&!!live.truth" @sample="remember"/>
      <button id="recent" :disabled="!canReplayClip" @click="replay(playback.clip,0)"><svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="m10 8 6 4-6 4Z"/></svg>本次回放</button>
    </div>
    <button id="power" class="subtle" :hidden="!live.active" :disabled="lock||live.phase==='stopping'" @click="shutdown">结束仿真</button>
    </Teleport>
    <div class="simModes">
    <SimulationTabs :manual="ui.manual" :dashboard="dashboard" @manual="manual" @auto="auto" @experiment="experiment"/>
      <div class="viewOptions">
          <select id="lens" v-model="ui.lens" :disabled="!ui.world" aria-label="三维视角"><option value="follow">跟随</option><option value="free">自由</option><option value="top">俯视</option><option value="first">第一人称</option></select>
          <button id="layers" :aria-expanded="ui.layers" @click="ui.layers=!ui.layers"><svg viewBox="0 0 24 24"><path d="m2 7 10-5 10 5-10 5zM2 12l10 5 10-5M2 17l10 5 10-5"/></svg>图层</button>
        <div class="ws-switch" role="group" aria-label="主视图"><button id="flat" :aria-pressed="!space" @click="ui.space=false" title="二维地图">2D</button><button id="space" :aria-pressed="space" @click="ui.space=true" :disabled="!ui.world" title="三维场景">3D</button></div>
      </div>
    </div>
    <div class="board">
      <article class="stage">
        <div id="view" ref="stage">
          <canvas id="map" ref="mapCanvas" :data-tool="ui.tool==='pick'&&(ui.manual||goalLocked)?'pan':ui.tool" aria-label="SLAM 占据栅格。点击选目标，拖动设置朝向，滚轮缩放"></canvas>
          <div class="stageBadge"><b>室内实验场</b><span id="source" :data-live="!!live.active&&!session.failed&&!playback.replaying" v-text="source"></span><small v-if="!ui.manual&&!playback.replaying">Nav2 · Lyrical</small></div>
          <div id="layerMenu" :hidden="!ui.layers">
            <label><input type="checkbox" id="showLaser" v-model="options.showLaser">激光回波</label>
            <label><input type="checkbox" id="showGlobal" v-model="options.showGlobal">全局代价地图</label>
            <label><input type="checkbox" id="showLocal" v-model="options.showLocal">局部代价地图</label>
            <label><input type="checkbox" id="showTrail" v-model="options.showTrail">实际轨迹</label>
            <label><input type="checkbox" id="showCloud" v-model="options.showCloud">定位不确定性</label>
          </div>
          <div id="mapTools" :hidden="space">
            <button id="pick" :aria-pressed="ui.tool==='pick'" @click="ui.tool='pick'"  title="选择目标" aria-label="选择目标"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="7"/><path d="M12 1v6m0 10v6M1 12h6m10 0h6"/></svg></button>
            <button id="pan" :aria-pressed="ui.tool==='pan'" @click="ui.tool='pan'"  title="平移" aria-label="平移"><svg viewBox="0 0 24 24"><path d="M2 12h20M12 2v20M5 9l-3 3 3 3m14-6 3 3-3 3M9 5l3-3 3 3M9 19l3 3 3-3"/></svg></button>
            <button id="box" :aria-pressed="ui.tool==='box'" @click="ui.tool='box'"  :disabled="boxLocked" title="放置临时障碍" aria-label="放置临时障碍"><svg viewBox="0 0 24 24"><path d="m12 2 9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10"/></svg></button>
            <button id="plus" @click="mapper.magnify(1.25)" title="放大" aria-label="放大">+</button><button id="minus" @click="mapper.magnify(.8)" title="缩小" aria-label="缩小">−</button>
            <button id="fit" @click="mapper.fit()" title="视图复位" aria-label="视图复位"><svg viewBox="0 0 24 24"><path d="M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6"/></svg></button>
          </div>
          <div id="empty" :hidden="!!current.map">等待扫描建图</div>
        </div>
        <div class="legend">
          <span class="robot">机身</span><span class="laser">激光</span><span class="path">全局路径</span><span class="arc">局部轨迹</span><span class="trail">已走轨迹</span>
          <span class="spacer"></span><small id="cursor">{{ui.cursor}}</small>
        </div>
        <div class="scrub" id="scrub" :hidden="!playback.replaying">
          <template v-if="playback.replaying">
            <select id="segment" aria-label="跳转到实录阶段" :hidden="!playback.navStart" :value="playback.cursor<playback.navStart?'map':'nav'" @change="seek($event.target.value==='map'?0:playback.navStart,true)">
              <option value="map">扫描建图</option><option value="nav">定位导航</option>
            </select>
            <button id="play" title="播放或暂停" @click="seek(ended?0:playback.cursor,!playback.playing)" v-text="playback.playing?'暂停':ended?'重播':'播放'"></button>
            <input id="seek" type="range" min="0" :max="playback.recording.length-1" :value="playback.cursor" @input="seek(+$event.target.value,false)" aria-label="实录进度">
            <span id="position">{{n(current.elapsed,1)}} / {{n(playback.recording.at(-1).elapsed,1)}} s</span>
            <button id="leave" @click="leave">退出回放</button>
          </template>
        </div>
      </article>
      <aside>
        <article class="twin">
          <div class="bar"><b id="twinTitle" v-text="space?'定位地图':'三维场景'"></b><small id="twinMode" v-text="space?'map · AMCL':'AS2 · 运动学'"></small>
            <button id="swapView" :disabled="!ui.world" @click="ui.space=!ui.space" aria-label="交换主副视图" title="交换主副视图"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 8h16l-4-4m4 12H4l4 4"/></svg></button></div>
          <div id="world" ref="inset"><span id="modelHint" :hidden="!!ui.world" v-text="ui.modelHint"></span></div>
          <div class="caption"><span id="coords" v-text="current.pose?xy(current.pose):'—'"></span><span id="heading" v-text="current.pose?'航向 '+deg(current.pose[2])+'°':'—'"></span></div>
        </article>
        <article class="task">
          <div class="bar">
            <b v-if="ui.manual" id="taskTitle">运动控制</b>
            <div v-else class="ws-switch taskModes" role="group" aria-label="导航任务">
              <button id="singleMode" :disabled="goalLocked" :aria-pressed="!patrol" @click="setPatrol(false)">单点导航</button>
              <button id="patrolMode" :disabled="goalLocked" :aria-pressed="patrol" @click="setPatrol(true)">多点巡检</button>
            </div>
            <span id="phase" :data-phase="current.phase">{{phaseLabel}}</span>
          </div>
          <div class="form">
            <div id="device-controls" :hidden="!ui.manual">
              <div class="pad">
                <button v-for="[key,label,icon] in directions" :key="key" :data-key="key" :disabled="!movable"
                        :class="{held:controls.keys.has(key)}" @pointerdown="controls.pointer"
                        @lostpointercapture="controls.release(key)" @contextmenu.prevent>
                  <svg viewBox="0 0 24 24" aria-hidden="true"><path :d="icon"/></svg>
                  <span>{{label}}</span><kbd>{{key}}</kbd>
                </button>
              </div>
              <div class="driveSettings">
                <label>速度 <output id="rate">{{(ui.pace/10).toFixed(1)}}</output> m/s<input id="pace" type="range" min="1" max="10" v-model.number="ui.pace" aria-label="移动速度"></label>
                <select id="gait" v-model="ui.gait" aria-label="步态"><option value="trot">对角小跑</option><option value="walk">慢步</option><option value="high">高抬腿</option></select>
              </div>
              <div class="action"><button id="stand" @click="controls.posture(false)" :disabled="!movable">站立</button><button id="down" @click="controls.posture(true)" :disabled="!movable">趴下</button><button id="brake" @click="controls.clear();brake()" :disabled="!movable"><i></i>停止</button></div>
            </div>
            <div id="navForm" :hidden="ui.manual">
            <div v-if="patrol" class="patrolEditor">
              <div class="patrolTools">
                <span id="patrolProgress" :data-completed="completed" aria-live="polite">已到达 {{completed}} / {{stops.length}} 站</span>
                <button id="patrolExample" :disabled="goalLocked" @click="editStops([[0,.85,null],[0,1.65,null]])" title="用双站示例替换当前列表">双站示例</button>
                <button id="patrolClear" :disabled="goalLocked||!stops.length" @click="editStops([])">清空</button>
              </div>
              <ol id="patrolList" ref="patrolList" aria-label="巡检顺序，坐标单位米">
                <li v-for="(stop,i) in stops" :key="i" :data-waypoint="i" :aria-current="i===activeStop&&i>=completed?'step':null" :class="{visited:i<completed}">
                  <span class="stopNumber">{{i+1}}</span>
                  <span class="stopPosition" :title="xy(stop)">{{n(stop[0])}}, {{n(stop[1])}}</span>
                  <span class="stopYaw" :data-auto="!!automatic(i)" :title="automatic(i)?'随入站路径自动确定朝向':'手动指定朝向'">{{stop[2]===null?'随路':deg(stop[2])+'°'}}</span>
                  <button class="move-up" :disabled="goalLocked||!i" title="上移" :aria-label="'上移第 '+(i+1)+' 站'" @click="moveStop(i,-1)"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 15 6-6 6 6"/></svg></button>
                  <button class="move-down" :disabled="goalLocked||i===stops.length-1" title="下移" :aria-label="'下移第 '+(i+1)+' 站'" @click="moveStop(i,1)"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></button>
                  <button class="remove-stop" :disabled="goalLocked" title="删除" :aria-label="'删除第 '+(i+1)+' 站'" @click="editStops(ui.stops.filter((_,j)=>j!==i))"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg></button>
                </li>
              </ol>
              <div v-if="!stops.length" class="patrolEmpty">在二维地图点选 2–{{maxStops}} 站，默认随路，拖动指定朝向</div>
            </div>
            <div v-else class="fields"><label>目标点<select id="goal" :disabled="goalLocked" :value="ui.preset" @change="chooseGoal"><option value="5,0,90">东侧工位</option><option value="-1.4,0,180">西侧入口</option><option value="3.25,2,0">北侧通道</option><option value="0,0,0">初始位置</option><option value="custom">地图选点</option></select></label>
            <label>朝向 °<input id="yaw" :disabled="goalLocked" v-model="ui.yaw" @change="changeYaw" type="number" min="-180" max="180" step="1"></label></div>
            <div class="meta">
              <span v-if="!patrol" id="target">{{xy(playback.replaying&&goal?goal:ui.selected)}}</span>
              <span v-else-if="stops.length===1">再添加至少 1 站</span>
              <span v-else-if="completed && completed===stops.length && current.phase==='arrived'">巡检完成</span>
              <span v-else-if="activeStop>=0">目标站 {{activeStop+1}}</span>
              <span v-else>坐标 X, Y · m</span>
              <span v-if="patrol && current.route_ids?.length" id="routeIds" :title="current.route_ids.join(' → ')">含起点 {{current.route_ids.length}} 节点</span>
              <span id="distance" v-text="length?'路径 '+n(length)+' m':''"></span>
            </div>
            <div class="action">
              <button id="plan" :disabled="planLocked" @click="plan(false)" v-text="session.pending&&!session.pending.execute||live.phase==='planning'?'规划中…':'预览路径'"></button>
              <button id="go" :data-pause="running" :disabled="goLocked" @click="running?act(()=>send('pause')):plan(true)" v-text="goLabel" class="primary"></button>
              <button id="cancel" :hidden="playback.replaying||!session.pending&&(!live.active||!live.goal||live.phase==='arrived')" :disabled="lock" @click="cancel" title="取消任务">取消</button>
            </div>
            </div>
            <button :class="{primary:ui.manual}" id="launch" :hidden="!!live.active||playback.replaying||session.restarting||!ui.manual&&!!live.map" :disabled="lock||session.failed" @click="act(()=>send('launch'))">{{ui.manual?'启动仿真':'启动仿真并建图'}}</button>
            <p id="message" :hidden="!phaseMessage" :data-error="!!session.notice||['error','blocked'].includes(live.phase)" v-text="phaseMessage" role="status"></p>
            <div class="extras"><a class="sample-link" title="点云示例" aria-label="点云示例" :href="dashboard+'/pointcloud'" ><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 8V4h4m10 0h4v4M3 16v4h4m10 0h4v-4M8 9h.01m4-2h.01m4 3h.01m-7 5h.01m5 1h.01m-2-4h.01"/></svg><span>点云示例</span></a><button id="replay" :disabled="!!live.active||playback.replaying||!playback.demo" @click="replay(playback.demo,Math.max(0,playback.demo.findIndex(s=>s.phase!=='mapping')))">实录回放</button><button id="rebuild" :disabled="lock||live.active||playback.replaying" @click="rebuild">重新建图</button><button id="clear" :disabled="playback.replaying||lock||inflight" :hidden="!live.crate" @click="act(()=>send('crate',{clear:true}))">移除障碍</button></div>
          </div>
        </article>
      </aside>
    </div>
    <div class="simStrip">
    <section id="metrics" aria-label="运行指标" :hidden="!metricsVisible">
      <div v-for="[id,label,value] in metrics" :key="id"><small v-text="label"></small><strong :id="id" v-text="metricsVisible?value:'—'"></strong></div>
    </section>
    <small id="resolution" v-text="current.map?'SLAM Toolbox · '+n(current.map.res,2)+' m/格':'SLAM Toolbox'"></small>
    <button id="showFeedback" ref="feedbackButton" :aria-expanded="ui.feedback" @click="ui.feedback=!ui.feedback" aria-controls="feedback"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12h5l3-8 4 16 3-8h5"/></svg>关节反馈</button>
    </div>
    <article class="feedback" id="feedback" :hidden="!ui.feedback">
      <div class="bar"><b>关节角度 · 运动学估算</b><button id="closeFeedback" @click="closeFeedback" aria-label="关闭关节反馈"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6"/></svg></button></div>
      <div id="angles"><span v-for="(angles,leg) in feedback.legs" :key="leg"><strong v-text="leg"></strong>{{angles}}</span></div>
      <div v-if="current.body && current.velocity">
        <small id="bodyVelocity">机身速度　前向 {{n(current.velocity[0])}}　横向 {{n(current.velocity[1])}} m/s</small>
        <small v-if="current.phase==='running'"> · {{current.lateral?'允许横移':'前向巡航'}}</small>
        <div><small>AS2 EDU 站立外形　{{[current.body.length,current.body.width,current.body.height].map(v=>Math.round(v*1000)).join(' × ')}} mm　约 {{current.body.mass}} kg</small></div>
      </div>
      <small id="sensor" v-text="feedback.sensor"></small>
      <footer><span id="stack">MuJoCo · ROS 2 Lyrical · SLAM Toolbox · AMCL · Nav2</span><span v-if="patrol&&!ui.manual">Route Server · Waypoint Follower</span><span>AS2 · 平面底盘与四足逆运动学</span></footer>
    </article>
  </div>
</template>
