<script setup>
import {computed, effectScope, inject, nextTick, reactive, shallowReactive, shallowRef, watch, useTemplateRef, onMounted, onBeforeUnmount} from 'vue'
import {useEventListener, useResizeObserver} from '@vueuse/core'
import {body, angle, headings, create} from '../services/planner.js'
import {actions, draftKey, gridPlace, gridTarget, readDraft, manualStep, maxGoals, patrolTracker, planPatrol} from '../services/patrol.js'
import {saveResult} from '../services/patrolStore.js'
import {linkRecording,plannedPath} from '../services/missionHistory.js'
import {gridView,gridWalls} from '../renderers/gridView.js'
import {useTeleop} from '../composables/useTeleop'
import {useVideo} from '../composables/useVideo'
import {useDevice} from '../stores/device'
import DeviceLink from '../components/DeviceLink.vue'
import CaptureMotion from '../sensors/CaptureMotion.vue'
import MotionPad from '../components/MotionPad.vue'
import MapViewTools from '../components/MapViewTools.vue'
import NavigationPanel from '../components/NavigationPanel.vue'
import SimulationRecorder from '../components/SimulationRecorder.vue'
import SwitchPrompt from '../components/SwitchPrompt.vue'
import css from '../styles/planner.css?inline'
import motionCss from '../styles/motion.css?inline'
import navigationPanelCss from '../styles/navigation-panel.css?inline'

const {map,mapId,mapName}=defineProps({map:{type:Object,required:true},mapId:String,mapName:String})
const bench=inject('bench',null)
const simulated=computed(()=>bench?.env==='sim')
const config=inject('config',null)
const liveManual=shallowRef(false)
const workspace=!!bench && config?.entry!=='sensors'
const device=workspace?useDevice():null
const hasVideo=computed(()=>!simulated.value&&device?.connected)
const recorder=useTemplateRef('recorder'), sample=shallowRef({})
const draftMap={...map,id:mapId,frame:map.mapFrame??map.frame??'map'}
const binding=computed(()=>bench&&mapId&&draftMap.frame==='map'&&/^[a-f0-9]{64}$/.test(map.version)?
  {kind:'grid',id:mapId,version:map.version,frame:'map',name:mapName||mapId}:null)
const canArchive=computed(()=>simulated.value&&workspace&&!!binding.value)
const key=draftKey(draftMap)
const empty=(i=-1)=>({i,a:null,action:'arrive'})
const draft=reactive({start:empty(),goals:[empty()],patrol:false,loops:1})
const goals=computed(()=>draft.patrol?draft.goals:draft.goals.slice(0,1))
const places=computed(()=>goals.value.map(goal=>gridPlace(map,goal)))
const markers=computed(()=>[draft.start,...goals.value])
const total=computed(()=>goals.value.length*(draft.patrol?draft.loops:1))
const routeAsset=shallowRef(null)
const host=useTemplateRef('host')
const surface=useTemplateRef('surface')
const root=shallowRef(null)
let canvas,ctx
onMounted(()=>{
  const sheet=new CSSStyleSheet()
  sheet.replaceSync(css+'\n'+navigationPanelCss+'\n'+motionCss)
  root.value=host.value.attachShadow({mode:'open'})
  root.value.adoptedStyleSheets=[sheet]
})
watch(surface,element=>{
  if(!element)return
  canvas=element
  ctx=canvas.getContext('2d')
  restore()
},{flush:'post'})
useResizeObserver(surface,()=>{if(p)draw()})
useEventListener(document,'visibilitychange',()=>{if(document.hidden)pause()})
useEventListener(window,'blur',()=>pause())
useEventListener(window,'pagehide',()=>{pause();finishReport('interrupted')})
onBeforeUnmount(()=>{pause();finishReport('interrupted');release();clearImages()})

const {width:w,height:h,resolution:r,pixels,replay}=map
const scale=r*100+' cm / 格'
const example=map.version==='94b751297c79c6004d5a79c9e0dd1e6f95382db7851933f02f64084edac89abb'
const comparison=replay?'紫色候选 · 灰色轨迹 · 相差 '+(100*Math.hypot(...replay.xy.map((v,k)=>v-replay.prior[k]))).toFixed(1)+' cm':''
let p,drag,view,controller,frame,previous,walls,elapsed=0,frameId=0,manualAt=0
const ui=shallowReactive({route:{path:[]},pad:3,compare:false,inflate:true,shape:true,layers:false,
  space:false,follow:false,pan:false,showPlan:true,showTrack:true,camera:true,
  playing:false,state:null,step:0,error:'',failure:'',active:0,saved:'',offset:0,report:'',
  manual:null,returning:false,images:[]})
const camera=workspace?useVideo(computed(()=>hasVideo.value&&ui.camera)):null
const count=computed(()=>ui.route.path.length)
const incomplete=computed(()=>draft.start.i<0||goals.value.some(g=>g.i<0)||draft.patrol&&goals.value.length<2)
const executing=computed(()=>!!ui.state&&!ui.state.done||ui.returning&&!ui.state)
const manual=computed(()=>!!ui.manual||liveManual.value)
const switchPrompt=useTemplateRef('switchPrompt')
async function checkGridSwitch(kind,name){
  if(!executing.value&&!manual.value&&!recorder.value?.active)return true
  const ok=await switchPrompt.value.ask({kind,name,action:'结束并切换',
    effects:'切换将结束当前本地预演和相关录制。',stop:ui.playing?pause:ui.manual?rejoin:null})
  if(!ok||bench.blocked)return false
  pause()
  finishReport('cancelled')
  recorder.value?.stop()
  return true
}
onMounted(()=>{if(bench)bench.checkGridSwitch=checkGridSwitch})
onBeforeUnmount(()=>{if(bench?.checkGridSwitch===checkGridSwitch)delete bench.checkGridSwitch})
const button=computed(()=>ui.playing?'暂停':ui.state?.done?'重新播放':ui.state?'继续播放':
  ui.returning?'确认继续':simulated.value?'开始预演':'播放路径')
const progress=computed(()=>ui.offset+(ui.state?.completed||0))
const recordable=computed(()=>!!count.value&&!manual.value&&!ui.state?.done&&(ui.step===0||!!ui.state))
const motion=computed(()=>{
  if(manual.value)return simulated.value?'栅格预演':'真机'
  if(!ui.state)return ui.failure||(ui.returning?'等待确认':count.value?'已规划':'待选点')
  if(ui.state.wait)return '停留 '+Math.ceil(ui.state.wait)+' 秒'
  const label=ui.state.done?'已完成':ui.playing?(simulated.value?'预演中':'预览中'):'已暂停'
  return label+' · '+ui.state.distance.toFixed(2)+' m'
})
watch(()=>ui.pad,rebuild)
watch(simulated,()=>{
  liveManual.value=false
  if(p){drag=null;finishReport('interrupted');plan()}
})
watch(()=>ui.inflate,()=>{paintGrid();draw()})
watch(liveManual,active=>{if(active)ui.follow=false})
watch(()=>[ui.shape,ui.compare,ui.space,ui.follow,ui.showPlan,ui.showTrack,liveManual.value],draw)

const grid=document.createElement('canvas')
grid.width=w;grid.height=h
function paintGrid(){
  const bg=grid.getContext('2d')
  for(let i=0;i<pixels.length;i++){
    bg.fillStyle=pixels[i]===0?'#b9d0e5':pixels[i]===127?'#132337':
      !ui.inflate?'#20394f':p.count[i]?'#21415b':'#55505a'
    bg.fillRect(i%w,h-1-Math.floor(i/w),1,1)
  }
}

// Preview history stays separate from sensor data and the optional simulation
// frame archive. Release ownership before writing so a view change can't duplicate a run.
let report=null,trail=[],lastSample=-1
function startReport(){
  trail=[]
  ui.report=''
  report={started:Date.now(),binding:binding.value,environment:simulated.value?'sim':'real',
    route:routeAsset.value,total:total.value,plan:plannedPath(ui.route.path.map(p=>p.xy)),
    telemetry:[],travel:0,at:0}
  recordPose('running',true)
}
function finishReport(status){
  const done=report
  if(!done)return
  report=null
  if(!done.binding)return
  const label=done.environment==='sim'?'栅格预演':'路径预览'
  const name=(done.route?.name||done.binding.name).slice(0,36)+' · '+label
  saveResult({name,binding:done.binding,...(done.route?.id?{routeId:done.route.id}:{}),
    environment:done.environment,status,total:done.total,completed:progress.value,started:done.started,
    track:trail,duration:elapsed,plan:done.plan,source:done.source,telemetry:done.telemetry,
    travel:done.travel,speedMax:done.speedMax,message:label+'，仅在本机栅格上运行。'})
    .catch(e=>{ui.report='未能保存任务结果 · '+e.message})
}
function pause(){
  if(ui.playing)recordPose('paused',true)
  ui.playing=false
  cancelAnimationFrame(frame)
}
function recordPose(phase,force=false){
  const pose=ui.manual||ui.state||ui.route.path[ui.step]
  if(!pose){sample.value={};return}
  if(!force&&elapsed-lastSample<.1)return
  lastSample=elapsed
  if(report){
    if(recorder.value?.active)linkRecording(report,recorder.value.summary?.id)
    const last=trail.at(-1)
    const delta=last?Math.hypot(pose.xy[0]-last[0],pose.xy[1]-last[1]):0
    if(!last||delta>0){
      if(trail.length===4096){
        trail=trail.filter((_,i)=>i%2===0)
        report.telemetry=report.telemetry.filter((_,i)=>i%2===0)
      }
      const speed=last&&phase!=='manual'&&elapsed>report.at?delta/(elapsed-report.at):null
      if(speed!==null)report.speedMax=Math.max(report.speedMax??0,speed)
      report.travel+=delta
      trail.push([...pose.xy])
      report.telemetry.push([elapsed,speed,null,null])
    }
    report.at=elapsed
  }
  if(!canArchive.value)return
  const xyh=[...pose.xy,pose.yaw]
  sample.value={active:true,run:map.version,frame:++frameId,t:elapsed,phase,truth:xyh,pose:xyh,
    mapFrame:'map',mapId:map.version,sourceMapId:mapId,completed:progress.value,stations:total.value}
}
function seek(step){
  pause()
  if(!ui.returning || step!==0){
    recorder.value?.stop()
    elapsed=0
  }
  release()
  controller=ui.state=null
  ui.failure=''
  ui.step=step
  draw()
  recordPose('preview',true)
}
function clearImages(){
  for(const image of ui.images)URL.revokeObjectURL(image.url)
  ui.images=[]
}
let imageGeneration=0
function snapshot(station){
  const generation=imageGeneration
  canvas.toBlob(blob=>{
    if(!blob||generation!==imageGeneration||!canvas.isConnected)return
    ui.images=[...ui.images,{station,url:URL.createObjectURL(blob)}]
  })
}
function animate(now){
  if(!ui.playing)return
  let remaining=Math.min((now-previous)/1000,.1)
  previous=now
  while(remaining>0&&!ui.state.done){
    const dt=Math.min(remaining,.02)
    const before=progress.value
    ui.state=controller.tick(dt)
    elapsed+=dt
    recordPose(ui.state.done?'arrived':ui.state.wait?'dwell':'running',before!==progress.value||ui.state.done)
    if(progress.value!==before && goals.value[before%goals.value.length].action==='snapshot'){
      ui.step=ui.state.index
      draw()
      snapshot(before+1)
    }
    remaining-=dt
  }
  ui.step=ui.state.index
  if(ui.state.done){
    ui.playing=false
    finishReport('completed')
    nextTick(()=>recorder.value?.stop())
  }else frame=requestAnimationFrame(animate)
  draw()
}
function play(){
  if(ui.playing)return pause()
  if(manual.value||!count.value)return
  if(ui.state?.done&&ui.returning)plan()
  if(!ui.state&&ui.step)seek(0)
  if(!ui.state||ui.state.done){
    if(!ui.returning){imageGeneration++;clearImages();elapsed=0}
    try{controller=patrolTracker(p,ui.route)}
    catch(err){seek(0);ui.failure=err.message;return}
    ui.state=controller.snapshot()
    ui.step=0
  }
  if(!report)startReport()
  ui.playing=true;previous=performance.now()
  frame=requestAnimationFrame(animate)
}
useEventListener(window,'keydown',event=>{
  if(event.code==='Escape')ui.layers=false
  if(manual.value||!ui.playing||event.isComposing||document.querySelector('dialog[open]'))return
  if(event.code==='Space'||event.code==='Escape'){event.preventDefault();pause()}
},{capture:true})

function rebuild(){
  p=create(map,ui.pad/100)
  paintGrid()
  plan()
}
function reset(){
  draft.start=empty(example?7044:-1)
  draft.goals=[empty(example?9847:-1)]
  draft.patrol=false
  draft.loops=1
  ui.active=example?1:0
  if(ui.pad===3)rebuild()
  else ui.pad=3
}
function restore(){
  let raw=bench?.drafts?.get(key)
  try{if(!raw&&key)raw=localStorage.getItem(key)}catch{}
  let saved=readDraft(raw,draftMap)
  // Older drafts used the exact grid digest and transform without an asset id.
  if(!saved&&!raw&&mapId&&draftMap.frame==='map'&&map.version){
    const previous=draftKey(map)
    try{saved=readDraft(localStorage.getItem(previous),map)}catch{}
  }
  if(!saved)return reset()
  Object.assign(draft,{start:saved.start,goals:saved.goals,patrol:saved.patrol,loops:saved.loops||1})
  ui.active=draft.start.i<0?0:1
  if(ui.pad===saved.pad)rebuild()
  else ui.pad=saved.pad
}
function persist(){
  const raw=JSON.stringify({key,...draft,pad:ui.pad})
  if(key&&bench)bench.drafts.set(key,raw)
  return raw
}
function saveTask(){
  try{localStorage.setItem(key,persist());ui.saved='已保存到本机浏览器'}
  catch{ui.saved='本机浏览器无法保存草稿'}
}
function selectMode(patrol){
  if(executing.value||manual.value)return
  draft.patrol=patrol
  if(patrol&&draft.goals.length===1&&draft.goals[0].i>=0)draft.goals.push(empty())
  ui.active=markers.value.findIndex(v=>v.i<0)
  if(ui.active<0)ui.active=1
  plan()
}
function applyPlaces({patrol,points,loops,index}){
  if(executing.value||manual.value)return
  try{
    const targets=points.map(point=>gridTarget(map,point))
    Object.assign(draft,{goals:targets,patrol,loops:loops||1})
    ui.active=draft.start.i<0?0:Math.max(0,Math.min(index||0,targets.length-1))+1
    plan()
  }catch(e){
    draft.goals=[empty()]
    ui.active=draft.start.i<0?0:1
    plan()
    ui.error=e.message
  }
}
function setLoops(loops){
  if(executing.value||manual.value)return
  draft.loops=loops
  plan()
}
function addStation(){
  if(goals.value.length>=maxGoals)return
  draft.goals.push(empty())
  ui.active=draft.goals.length
  plan()
}
function reorder(index,delta){
  const [item]=draft.goals.splice(index,1)
  if(delta)draft.goals.splice(index+delta,0,item)
  ui.active=Math.min(draft.goals.length,index+delta+1)
  plan()
}
function locationOf(point){
  const place=gridPlace(map,point)
  if(!place)return '未选择'
  return place.x.toFixed(2)+', '+place.y.toFixed(2)+' m · '+(place.yaw===null?'自动':place.yaw+'°')
}
function cancel(){
  pause()
  finishReport('cancelled')
  plan()
}
function plan(start=draft.start,offset=0){
  ui.returning=start!==draft.start
  ui.offset=offset
  ui.saved=''
  if(!ui.returning){imageGeneration++;clearImages();trail=[];persist()}
  let error=''
  for(const [k,{i,a}] of [start,...goals.value].entries()){
    const name=!k?'起点':draft.patrol?'第 '+k+' 站':'终点'
    if(i<0)error='请选择'+name
    else if(pixels[i]!==254)error=name+(pixels[i]===127?'在未知区':'在障碍物上')
    else if(!p.count[i])error=name+'在膨胀区'
    else if(a!==null&&!p.fits(i,a))error=name+'朝向受阻，请单击自动选朝向'
    if(error)break
  }
  if(!error&&draft.patrol&&goals.value.length<2)error='巡检至少需要两站'
  ui.route=error?{path:[]}:planPatrol(p,start,goals.value,draft.patrol?draft.loops:1,offset)
  ui.error=error||ui.route.error
  seek(0)
}
function realTakeover(){
  pause()
  drag=null
  liveManual.value=true
}

const controls=shallowRef(null)
let scope,keys
function release(){
  keys?.abort()
  scope?.stop()
  scope=keys=null
  controls.value=ui.manual=null
}
function rejoin(){
  if(!ui.manual)return
  elapsed+=(performance.now()-manualAt)/1000
  plan({...ui.manual,manual:true},progress.value)
}
function takeover(){
  if(!simulated.value||ui.manual||!count.value||ui.state?.done||ui.state?.wait)return
  pause()
  drag=null
  ui.manual=ui.route.path[ui.state?.index||0]
  manualAt=performance.now()
  recordPose('manual',true)
  ui.step=ui.state?.index||0
  ui.failure=''
  draw()
  keys=new AbortController()
  scope=effectScope()
  let last=0
  controls.value=scope.run(()=>useTeleop({ui,config,available:()=>!!ui.manual&&simulated.value,
    act:run=>run(),stop:lock=>{if(lock)rejoin()},signal:keys.signal,
    drive:command=>{
      const {vx,vy,wz}=command, now=performance.now()
      if(!vx&&!vy&&!wz){last=0;return true}
      if(now<last)return true
      const next=manualStep(p,ui.manual,command)
      if(!next){ui.failure='前方受阻，已停止';return false}
      last=now+1000*(wz?angle/Math.abs(wz):Math.hypot(...next.xy.map((x,i)=>x-ui.manual.xy[i]))/Math.hypot(vx,vy))
      ui.manual=next
      elapsed+=(now-manualAt)/1000
      manualAt=now
      recordPose('manual',true)
      ui.failure=''
      draw()
      return true
    }}))
}
// Keep projection and hit tests paired. Switching views never moves a goal.
let center=[w/2,h/2],zoom=1
function focusRobot(){
  if(ui.follow&&view)center=view.center
  ui.follow=!ui.follow
}
function fit(){
  ui.follow=false
  zoom=1
  center=[w/2,h/2]
  draw()
}
function magnify(factor,event){
  if(!view)return
  const next=Math.max(.5,Math.min(16,zoom*factor))
  if(event&&!ui.follow){
    const point=view.floor(event.offsetX,event.offsetY)
    center=point.map((v,k)=>v+(center[k]-v)*zoom/next)
  }
  zoom=next
  draw()
}
function draw(){
  if(!p||!canvas)return
  const W=canvas.clientWidth,H=canvas.clientHeight,d=Math.min(2,devicePixelRatio)
  if(!W||!H)return
  if(canvas.width!==Math.round(W*d)||canvas.height!==Math.round(H*d)){
    canvas.width=Math.round(W*d);canvas.height=Math.round(H*d)
  }
  const path=ui.route.path,j=ui.step
  const pose=ui.manual||ui.state||path[j]
  const focus=ui.follow&&pose?pose.xy.map((v,k)=>(v-map.origin[k])/r):center
  view=gridView(map,W,H,focus,zoom,ui.space)
  const {scale:s,cell,world}=view
  const unit=s/r
  ctx.setTransform(d,0,0,d,0,0)
  ctx.fillStyle='#101f34';ctx.fillRect(0,0,W,H)
  ctx.save()
  view.plane(ctx)
  ctx.scale(1,-1)
  ctx.imageSmoothingEnabled=false
  ctx.drawImage(grid,0,-h,w,h)
  if(ui.space){
    ctx.scale(1,-1)
    walls??=gridWalls(map)
    walls(ctx)
  }
  ctx.restore()
  function line(points,project,color,width){
    ctx.beginPath()
    for(const pt of points)ctx.lineTo(...project(pt))
    ctx.lineJoin=ctx.lineCap='round'
    ctx.strokeStyle=color;ctx.lineWidth=width;ctx.stroke()
  }
  if(path.length&&ui.showPlan){
    line(path,v=>cell(v.i),'#11243c',6)
    line(path,v=>cell(v.i),'#6bb1ff',3)
  }
  if(ui.showTrack&&trail.length)line(trail,world,'#31e1c1',3)
  ui.pose=pose?pose.xy.map(v=>v.toFixed(2)).join(', ')+' m · '+(pose.yaw*180/Math.PI).toFixed(1)+'°':'—'
  if(replay&&ui.compare){
    for(const [pt,color] of [[replay.prior,'#657787'],[replay.xy,'#b37af3']]){
      const [x,y]=world(pt)
      ctx.beginPath();ctx.arc(x,y,5,0,Math.PI*2)
      ctx.fillStyle=color;ctx.fill();ctx.strokeStyle='white';ctx.lineWidth=1.5;ctx.stroke()
    }
    const [x,y]=replay.xy
    line([replay.xy,[x+.3*Math.cos(replay.yaw),y+.3*Math.sin(replay.yaw)]],world,'#b37af3',2)
  }
  const passed=progress.value?(progress.value-1)%goals.value.length+1:0
  for(const [k,point] of markers.value.entries()){
    if(point.i<0)continue
    const color=k<=passed?'#06836e':'#ca5825'
    const label=!k?'起':draft.patrol?String(k):'终'
    const [x,y]=cell(point.i)
    ctx.beginPath();ctx.arc(x,y,11,0,Math.PI*2);ctx.fillStyle=color;ctx.fill()
    ctx.strokeStyle='white';ctx.lineWidth=2;ctx.stroke()
    ctx.fillStyle='white';ctx.textAlign='center';ctx.font='bold 12px sans-serif';ctx.fillText(label,x,y+4)
    if(point.a!==null){
      const [tx,ty]=view.pixel(point.i%w+.5+Math.cos(point.a*angle)*22/s,
        Math.floor(point.i/w)+.5+Math.sin(point.a*angle)*22/s)
      line([[x+.7*(tx-x),y+.7*(ty-y)],[tx,ty]],v=>v,'white',3)
    }
  }
  const aiming=drag?.i!=null&&drag.a!==null
  if((pose||aiming)&&!liveManual.value){
    const [x,y]=aiming?p.world(drag.i):pose.xy
    ctx.save()
    view.plane(ctx)
    ctx.translate((x-map.origin[0])/r,(y-map.origin[1])/r)
    ctx.rotate(aiming?drag.a*angle:pose.yaw)
    ctx.scale(1/s,-1/s)
    if(aiming||ui.shape){
      ctx.strokeStyle='#dceffecc';ctx.lineWidth=1.3
      for(const m of [0,p.pad]){
        if(m)ctx.setLineDash([4,3])
        ctx.strokeRect(-(body.rear+m)*unit,-(body.halfWidth+m)*unit,
          (body.rear+body.front+2*m)*unit,2*(body.halfWidth+m)*unit)
      }
      ctx.setLineDash([])
    }
    const tip=Math.max(21,.42*unit),arrow=aiming?'white':'#51edff'
    line([[0,0],[tip,0],[tip-8,-5],[tip,0],[tip-8,5]],v=>v,arrow,2)
    if(!aiming)drawAS2(ctx,unit,ui.manual?null:ui.state,path)
    ctx.restore()
  }
  const reference=[.05,.1,.25,.5,1,2,5,10,20,50,100].findLast(v=>v*unit<=85)||.05
  ui.ruler=(reference<1?Math.round(reference*100)+' cm':reference+' m')
  ui.rulerWidth=reference*unit
}
function startDrag(e){
  ui.layers=false
  if(!view||!e.isPrimary)return
  const [x,y]=view.floor(e.offsetX,e.offsetY)
  if(ui.pan||manual.value||executing.value||e.button===1||e.button===2||e.altKey){
    center=view.center
    ui.follow=false
    drag={floor:[x,y],id:e.pointerId}
  }else{
    if(e.button!==0)return
    const i=p.cell(Math.floor(x),Math.floor(y))
    if(i<0)return
    drag={i,a:null,x:e.offsetX,y:e.offsetY,id:e.pointerId}
  }
  canvas.setPointerCapture(e.pointerId)
}
function moveDrag(e){
  if(drag?.id!==e.pointerId)return
  const pt=view.floor(e.offsetX,e.offsetY)
  if(drag.floor)center=center.map((v,k)=>v+drag.floor[k]-pt[k])
  else{
    const [x,y]=view.floor(drag.x,drag.y)
    drag.a=Math.hypot(e.offsetX-drag.x,e.offsetY-drag.y)<8?null:
      (Math.round(Math.atan2(pt[1]-y,pt[0]-x)/angle)+headings)%headings
  }
  draw()
}
function cancelDrag(){drag=null;draw()}
function finishDrag(e){
  if(drag?.id!==e.pointerId)return
  moveDrag(e)
  if(drag.floor||manual.value||executing.value)return cancelDrag()
  const {i,a}=drag
  drag=null
  Object.assign(markers.value[ui.active],{i,a})
  if(p.poses(i,a).length){
    if(!ui.active)ui.active=1
    else if(draft.patrol&&markers.value[ui.active+1]?.i===-1)ui.active++
  }
  plan()
}
function save(){
  const route=ui.route;
  if(!route.path.length)return;
  const data={offline_only:true,map_sha256:map.version,frame:draftMap.frame,resolution:r,origin:map.origin,
    body_m:body,margin_m:p.pad,loops:draft.patrol?draft.loops:1,length_m:route.length,stations:route.stops,poses:route.path.map(({xy,yaw})=>({xy_m:xy,yaw_rad:yaw}))};
  const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:"application/json"}));
  a.download="as2-offline-"+map.version.slice(0,8)+".json";a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),1000);
};

// Top view in millimetres, nose along +X. Visual gait only, independent of collision geometry.
function drawAS2(ctx, pixelsPerMetre, state, path){
  ctx.save();
  ctx.scale(pixelsPerMetre/1000,pixelsPerMetre/1000);
  ctx.lineCap="round";ctx.lineJoin="round";
  const detail=pixelsPerMetre>105;
  const ink="#101e2e", dark="#273b51", light="#eef6fc", cyan="#49f6ff";
  function finish(fill,stroke,width){
    if(fill){ctx.fillStyle=fill;ctx.fill();}
    if(stroke){ctx.strokeStyle=stroke;ctx.lineWidth=width;ctx.stroke();}
  }
  function box(x,y,w,h,r,...paint){
    ctx.beginPath();ctx.roundRect(x,y,w,h,r);finish(...paint);
  }
  function disk(x,y,r,...paint){
    ctx.beginPath();ctx.arc(x,y,r,0,Math.PI*2);finish(...paint);
  }
  function line(points,color,width){
    ctx.beginPath();
    for(const [x,y] of points)ctx.lineTo(x,y);
    finish(null,color,width);
  }
  function metal(radius,colors){
    const g=ctx.createLinearGradient(0,-radius,0,radius);
    colors.forEach((v,i)=>g.addColorStop(i/(colors.length-1),v));
    return g;
  }
  const shell=metal(102,["#7891ae","#e2edf6","#ffffff","#d4e0ea","#8298ad"]);
  const frame=metal(115,["#0e1c2d","#4c6077","#26394e","#0b1625"]);
  let fore=0,lateral=0,turn=0;
  if(state&&!state.done&&state.index<path.length-1){
    const a=path[state.index],b=path[state.index+1];
    const dx=b.xy[0]-a.xy[0],dy=b.xy[1]-a.xy[1],d=Math.hypot(dx,dy);
    if(d){
      const c=Math.cos(state.yaw),s=Math.sin(state.yaw);
      fore=(c*dx+s*dy)/d;lateral=(c*dy-s*dx)/d;
    }else turn=Math.sign(Math.sin(b.yaw-a.yaw));
  }
  box(-303,-111,608,228,76,"#13233742");
  for(const side of [-1,1])for(const end of [-1,1]){
    ctx.save();ctx.scale(1,side);
    const hip=end*199-12;
    const swing=Math.sin(state?.phase||0)*side*end;
    const lift=Math.max(0,Math.cos(state?.phase||0)*side*end)*(state&&!state.done?1:0);
    const foot=hip+end*85-30*swing*(fore+turn*side*.64);
    const y=155+9*swing*(side*lateral+turn*end*.7)-9*lift;
    const knee=[hip+end*(46-15*lift),136];
    box(foot-25,y-22,50,44,17,ink);
    line([[foot,y],knee,[hip,125]],ink,40);
    line([[foot,y],knee],"#73879a",14);
    disk(foot,y,11,"#526981");
    line([knee,[hip,125]],"#b3c6d8",24);
    disk(...knee,20,dark);disk(...knee,10,"#859cb2");
    box(hip-54,60,112,106,33,frame,ink,10);
    box(hip-37,115,78,40,16,"#859bad");
    box(hip-32,124,68,23,10,ink);
    box(hip-24,129,48,13,6,"#ffa22d");
    ctx.restore();
  }
  box(-307,-105,584,210,69,frame,ink,12);
  box(-314,-61,55,122,17,ink);
  for(const side of [-1,1]){
    ctx.save();ctx.scale(1,side);
    box(-312,18,13,35,5,"#ff654f");
    box(-126,83,242,28,12,ink);
    line([[-109,94],[83,94]],"#8094a7",7);
    ctx.restore();
  }
  box(-284,-88,517,176,48,shell,"#b4cad9",5);
  box(-246,-57,254,114,25,frame,"#657c92",6);
  if(detail){
    for(let x=-214;x<-110;x+=22)line([[x,-33],[x-10,33]],"#0c1827",10);
    for(const side of [-1,1])for(const x of [-252,36,191])
      disk(x,side*65,7,"#596e86","#fff",3);
  }
  box(-99,-40,85,80,16,"#12273b");
  line([[-75,-23],[-49,0],[-75,23]],cyan,13);
  disk(109,0,67,"#526881","#f8fcff",8);
  disk(109,0,55,ink);
  disk(109,0,38,dark,cyan,10);
  disk(109,0,22,"#101d32");disk(116,-8,8,"#a2dbea");
  box(214,-80,103,160,36,frame,ink,9);
  box(253,-63,56,126,22,ink);
  box(274,-48,16,96,8,cyan);
  for(const side of [-1,1])disk(239,side*50,9,light);
  ctx.restore();
}
</script>

<template>
  <SwitchPrompt ref="switchPrompt"/>
  <div ref="host">
    <Teleport v-if="bench" defer to="#pageActions">
      <DeviceLink v-if="workspace&&!simulated&&!liveManual"/>
      <SimulationRecorder v-if="canArchive" ref="recorder" mode="grid" :frame="sample" :available="recordable"/>
      <button v-if="!liveManual" id="pausePreview" :disabled="!ui.playing&&!ui.manual"
        @click="ui.manual?rejoin():pause()">{{ ui.manual?'停止并锁定':simulated?'暂停预演':'暂停预览' }}</button>
    </Teleport>
    <Teleport v-if="root" :to="root">
      <main id="routePlanner">
        <article class="mapCard">
          <div class="mapArea">
            <canvas ref="surface" @pointerdown="startDrag" @pointermove="moveDrag" @contextmenu.prevent
              @pointercancel="cancelDrag" @pointerup="finishDrag" @wheel.prevent="magnify(Math.exp(-$event.deltaY*.0015),$event)"
              :class="{panning:ui.pan||executing||manual}" title="点击选点，拖动设置朝向，右键平移，滚轮缩放" id="map" aria-label="导航栅格地图"></canvas>
            <MapViewTools class="gridTools" v-model:space="ui.space" :follow="ui.follow" :disable-follow="!count||liveManual"
                          :layers="ui.layers" @toggle-follow="focusRobot" @toggle-layers="ui.layers=!ui.layers">
              <template #pan><button :aria-pressed="ui.pan" @click="ui.pan=!ui.pan" title="也可按住右键拖动">平移</button></template>
              <button v-if="hasVideo" :aria-pressed="ui.camera" @click="ui.camera=!ui.camera">相机</button>
            </MapViewTools>
            <div class="mapLayerMenu" v-show="ui.layers" @keydown.esc="ui.layers=false">
              <label><input type="checkbox" v-model="ui.showPlan">计划路径</label>
              <label><input type="checkbox" v-model="ui.showTrack">预演轨迹</label>
              <label><input type="checkbox" id="shape" v-model="ui.shape">机体轮廓</label>
              <label><input type="checkbox" id="inflate" v-model="ui.inflate">膨胀区域</label>
              <label v-if="comparison"><input type="checkbox" id="compare" v-model="ui.compare">定位对比</label>
            </div>
            <div v-if="!ui.layers&&(ui.space||ui.compare)" id="replay">
              <span v-if="ui.space">3D 栅格 · 障碍高度为示意值</span>
              <span v-if="ui.compare">{{ comparison }}</span>
            </div>
            <div class="mapZoom" role="group" aria-label="地图缩放">
              <button aria-label="放大地图" @click="magnify(1.35)">＋</button>
              <button aria-label="缩小地图" @click="magnify(1/1.35)">−</button>
              <button aria-label="查看全图" id="zoom" @click="fit">⌖</button>
            </div>
            <div class="ruler">{{ ui.ruler }}<i :style="{width:ui.rulerWidth+'px'}"></i></div>
            <div v-if="hasVideo&&ui.camera" class="mapCamera">
              <video ref="video" autoplay muted playsinline aria-label="真机前置相机" v-show="camera.visible.value"></video>
              <span>前置相机 · {{ camera.status.value }}</span><button @click="camera.toggle">{{ camera.label.value }}</button>
            </div>
            <div id="mapHint" v-if="manual||executing||ui.pan">{{ liveManual?'真机遥控 · 未接入实时定位':ui.manual?'栅格接管 · 仅在已验证区域移动':ui.playing?'正在'+(simulated?'预演':'预览')+' · 空格暂停':
              executing?'已暂停 · 等待确认':'平移模式' }}</div>
          </div>
          <div class="legend" :class="{plain:!ui.inflate}">
            <span>障碍物</span><span>未知</span><span>膨胀区</span><span>可通行</span>
            <span v-if="ui.showPlan">计划路径</span><span v-if="ui.showTrack" class="trail">预演轨迹</span>
            <small id="scale">{{ scale }} · {{ map.version?.slice(0,8) }}</small>
          </div>
        </article>
        <NavigationPanel grid :binding="binding" :route="routeAsset" :patrol="draft.patrol"
          :executing="executing" :manual="manual" :progress="progress" :total="total"
          :status="motion" :points="places" :active="ui.active-1" :loops="draft.loops" @update:loops="setLoops"
          @mode="selectMode" @apply="applyPlaces" @route="routeAsset=$event">
          <template #status><output role="status" id="motion">{{ motion }}</output></template>
          <template #manual>
            <template v-if="liveManual&&!simulated">
              <p class="manualWarning">遥控将作用于真机。地图无实时位置，请先确认设备已静止。</p>
              <CaptureMotion takeover/>
              <button id="returnTask" @click="liveManual=false">锁定并返回规划</button>
            </template>
            <template v-else-if="ui.manual">
              <p>预演已暂停，返回时从当前位置重新规划。</p>
              <MotionPad :sim="controls"/>
              <output role="status">{{ ui.failure || locationOf(ui.manual) }}</output>
              <button id="returnTask" @click="rejoin">返回任务并重新规划</button>
            </template>
          </template>
          <template #editor>
            <div class="siteGoals">
              <button class="point" id="start" :aria-pressed="!ui.active" @click="ui.active=0">起点 <output>{{ locationOf(draft.start) }}</output></button>
              <div class="stops">
                <div v-for="(goal,k) in goals" :key="k" class="station">
                  <button class="point" :id="k?'goal'+k:'goal'" :aria-pressed="ui.active===k+1" @click="ui.active=k+1">
                    {{ draft.patrol?'站点 '+(k+1):'终点' }} <output>{{ locationOf(goal) }}</output>
                  </button>
                  <div class="stationTools"><span>到站动作</span>
                    <select v-model="goal.action" :aria-label="'第 '+(k+1)+' 站到站动作'" @change="plan()">
                      <option v-for="(label,id) in actions" :key="id" :value="id">{{ label }}</option>
                    </select>
                    <template v-if="draft.patrol">
                      <button :disabled="!k" @click="reorder(k,-1)" :aria-label="'上移站点 '+(k+1)">↑</button>
                      <button :disabled="k===goals.length-1" @click="reorder(k,1)" :aria-label="'下移站点 '+(k+1)">↓</button>
                      <button :disabled="goals.length===1" @click="reorder(k,0)" :aria-label="'移除站点 '+(k+1)">移除</button>
                    </template>
                  </div>
                </div>
              </div>
              <button id="addStation" v-if="draft.patrol" :disabled="goals.length>=maxGoals" @click="addStation">＋ 添加站点</button>
            </div>
          </template>
          <template #execution>
            <div v-if="draft.patrol">第 {{ Math.min(draft.loops,1+Math.floor(progress/goals.length)) }} / {{draft.loops}} 圈</div>
            <output id="pose">{{ui.pose}}</output>
          </template>
          <template #actions>
            <div id="result" role="status" :class="{error:!count&&!incomplete}">
              {{ count?'路径长度':ui.error }}<strong v-if="count">{{ ui.route.length.toFixed(2) }} m</strong>
            </div>
            <div class="row">
              <button id="stop" v-if="executing" @click="cancel">取消</button>
              <button v-if="simulated" id="takeover" :disabled="!count||ui.state?.done||!!ui.state?.wait" @click="takeover">人工接管</button>
              <button v-else-if="workspace" id="manualControl" @click="realTakeover">人工接管</button>
              <button id="go" :disabled="!count" @click="play">{{ button }}</button>
            </div>
            <p v-if="ui.returning&&!ui.state&&count" role="status">已重新规划剩余 {{ total-progress }} 站，请核对路径。</p>
            <p v-if="!simulated">仅本机预览，真机自主导航未接入。</p>
            <div v-if="!executing" class="row utility">
              <button id="reset" @click="reset">{{ example?'恢复示例':'重置' }}</button>
              <button id="saveTask" :disabled="!key" @click="saveTask">保存草稿</button>
              <button id="save" :disabled="!count" @click="save">导出路径</button>
            </div>
            <small v-if="ui.saved||ui.report" role="status">{{ ui.saved||ui.report }}</small>
            <button v-if="bench&&!simulated&&!executing" id="rehearse" @click="bench.switchTo('sim')">在仿真中预演</button>
            <a v-for="image in ui.images" :key="image.url" :href="image.url" :download="'station-'+image.station+'.png'">下载第 {{ image.station }} 站地图快照</a>
          </template>
          <template #advanced>
            <label for="pad">单侧余量 <output id="margin">{{ ui.pad }} cm</output></label>
            <input id="pad" type="range" min="0" max="15" :disabled="executing" v-model.number="ui.pad" aria-label="单侧余量厘米">
            <label for="step">路径检查 <output>{{ ui.pose }}</output></label>
            <input id="step" type="range" min="0" :value="ui.step" :max="Math.max(0,count-1)" :disabled="executing||count<2" @input="seek(+$event.target.value)" aria-label="路径检查">
            <p v-if="simulated">栅格预演仅检查平面轮廓与通行空间。</p>
            <p>地图 {{ map.version?.slice(0,12) }} · {{ scale }} · 朝向步长 {{ 360/headings }}°</p>
          </template>
        </NavigationPanel>
      </main>
    </Teleport>
  </div>
</template>

<style scoped>
#pausePreview{padding:0 10px;min-height:32px;font-size:13px;color:#b5262a;background:#fff0f0;white-space:nowrap;border:1px solid #f4c8cc;border-radius:7px}
#pausePreview:disabled{color:#8495ab;background:white;border-color:var(--edge)}
</style>
