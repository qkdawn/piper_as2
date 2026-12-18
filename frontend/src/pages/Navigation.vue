<script setup>
import NearbyStops from '../components/NearbyStops.vue'
import NavigationDiagnostics from '../components/NavigationDiagnostics.vue'
import NavigationMap from '../components/NavigationMap.vue'
import MapViewTools from '../components/MapViewTools.vue'
import NavigationPanel from '../components/NavigationPanel.vue'
import '../styles/navigation-panel.css'
import {missionHistory} from '../services/missionHistory.js'
import {simulationActivity} from '../services/activities.js'
import {saveResult} from '../services/patrolStore.js'
import SimulationRecorder from '../components/SimulationRecorder.vue'
import SceneCapture from '../components/SceneCapture.vue'
import SimulationTabs from '../components/SimulationTabs.vue'
import SwitchPrompt from '../components/SwitchPrompt.vue'
import {switchPlan,switchReady} from '../services/simulationSwitch.js'
import SceneChoice from '../components/SceneChoice.vue'
import MotionPad from '../components/MotionPad.vue'
import {computed, inject, ref, shallowReactive, watch, watchEffect, onMounted, onBeforeUnmount, useTemplateRef} from 'vue'
import {useRoute} from 'vue-router'
import {sample,posture} from '../renderers/gait.js'
import {useTeleop} from '../composables/useTeleop.js'
import {manualSurvey,settled,useSimulationControl,useSimulationModes} from '../composables/useSimulationControl.js'
import {useSticks} from '../composables/useSticks.js'
import {chart} from '../renderers/map.js'
import {arena,laserHit,sceneCatalog,sceneFor,sceneTargets} from '../services/scenes.js'

const {standalone=false}=defineProps({standalone:Boolean})
const route=standalone?null:useRoute()
const config=inject('config',{})
const bench=inject('bench',{})
const draft=bench.simulationDraft
const routeTask=()=>route?.hash==='#capture'?'capture':
  standalone||route.path==='/lab'||route.hash==='#nav'?'nav':'operate'
const dashboard=standalone?'http://127.0.0.1:8765':''
const records=dashboard+'/sensors/?replay=latest&env=sim#'
const recorder=useTemplateRef('recorder')
const fullRecording=ref(false)
const mapCanvas=useTemplateRef('mapCanvas')
const stage=useTemplateRef('stage')
const inset=useTemplateRef('inset')
const patrolList=useTemplateRef('patrolList')
const feedbackButton=useTemplateRef('feedbackButton')
const options=shallowReactive({showLocations:false,showGlobal:false,showPlan:true,showPrediction:true,showCandidates:false,showStop:false,showLocal:false,showTrail:true,showLaser:true,showTerrain:false,
  showModel:false,showHistory:true,showRobot:true,followMap:false})
function panels(ui,signal){
  document.addEventListener('pointerdown',e=>{
    if(!e.target.closest('#feedback,#showFeedback'))ui.feedback=false
    if(!e.target.closest('#layerMenu,#layers'))ui.layers=false
  },{signal})
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape')ui.feedback=ui.layers=false
  },{signal})
}
const n=(v,k=2)=>Number.isFinite(v)?(Math.abs(v)<.5*10**-k?0:v).toFixed(k):'—'
const deg=h=>Math.round(Math.atan2(Math.sin(h),Math.cos(h))*180/Math.PI)
const phases={unmapped:'无图待命',manual:'遥操作',offline:'待启动',boot:'启动中',mapping:'建图中',localizing:'定位中',ready:'待命',planning:'规划中',
  preview:'已规划',starting:'启动跟踪',running:'导航中',braking:'制动中',arrived:'已到达',blocked:'未通过',
  paused:'已暂停',stopping:'关闭中',error:'运行异常'}
// Frames and clips contain large grids. Observe replacement, never proxy their samples.
const switching=ref(false)
const session=shallowReactive({live:{},shown:{},pending:null,busy:false,failed:false,restarting:false,notice:''})
const playback=shallowReactive({recording:null,playing:false,cursor:0,replaying:false,navStart:0,clip:[],demo:null,loading:null})
const maxStops=16
const views={operate:true,...draft?.views,capture:true,nav:true}
const scenes=shallowReactive({items:[arena],switching:'',loadingMap:'',error:''})
const initialGoal=sceneTargets(arena)
const ui=shallowReactive({task:routeTask(),patrol:false,stops:[],loops:1,route:null,yaw:90,scene:arena,sceneNotice:'',sceneError:false,options,
  selected:initialGoal.selected,preset:initialGoal.preset,
  tool:'pick',cursor:'map · m',lens:'follow',...draft?.edit,
  space:views[routeTask()],world:null,modelHint:'加载 AS2 模型…',feedback:false,layers:false,inset:true})
const navigation=computed(()=>ui.task==='nav')
const floating=computed(()=>ui.task!=='operate')
const captureSection=ref('实时建图')
const capture=computed(()=>ui.task==='capture')
const xy=p=>'X '+n(p[0])+'　Y '+n(p[1])+' m'
let lastMap=draft?.mapVersion,requestedMap
let watchToken=null,polling=false,since=0,recordingId=null,latestFrame='',generation=0
const lifetime=new AbortController()
const {signal}=lifetime
panels(ui,signal)
let mapper
const inflight=computed(()=>['boot','mapping','localizing','planning','starting','braking','stopping'].includes(session.live.phase))
// A patrol preview belongs to the entire ordered set, including headings.
const singleGoal=s=>s.goal&&s.auto_yaw?.[0]?[s.goal[0],s.goal[1],null]:s.goal
function matchesTask(s){
  if(s.scanPlanner&&s.goal)return true
  const same=(a,b)=>b&&a.every((v,i)=>v===b[i]||v!=null&&b[i]!=null&&Math.abs(v-b[i])<1e-5)
  if(!ui.patrol)return !s.waypoints?.length&&same(ui.selected,singleGoal(s))
  return (s.loops||1)===ui.loops&&ui.stops.length>=2&&ui.stops.length===s.waypoints?.length&&ui.stops.every((p,i)=>
    (p[2]===null)===!!s.auto_yaw?.[i]&&same(p[2]===null?p.slice(0,2):p,s.waypoints[i]))
}
function restoreTask(s){
  ui.patrol=!!s.waypoints?.length
  ui.loops=s.loops||1
  if(ui.patrol)ui.stops=s.waypoints.map((p,i)=>s.auto_yaw?.[i]?[p[0],p[1],null]:p)
  else if(s.goal){ui.selected=singleGoal(s);ui.preset='custom'}
}
const live=computed(()=>session.live)
const recordable=computed(()=>!session.restarting&&live.value.active&&!session.failed&&!playback.replaying&&
  !!live.value.truth&&!['boot','stopping','error'].includes(live.value.phase))
const surveying=computed(()=>manualSurvey(live.value))
const online=computed(()=>recordable.value&&(surveying.value||!['mapping','localizing'].includes(live.value.phase)))
const access=useSimulationControl({live,online,act,send,clear:clearInputs,fail,matches:matchesTask,returnRun:draft?.returnRun})
const {state:control,movable,canEnable,returning}=access
const manual=computed(()=>!navigation.value||surveying.value||!!control.saving||control.granted||control.waiting?.intent==='hold')
const autoSurvey=computed(()=>live.value.phase==='mapping'&&live.value.autoSurvey!==false&&!surveying.value&&!control.saving&&!live.value.saving)
const locationStatus=computed(()=>{
  const s=live.value
  if(session.failed)return '连接中断'
  if(playback.replaying)return '只读回放'
  if(!s.active)return s.map?'待定位':''
  if(s.phase==='mapping')return s.surveyPaused?'建图暂停':'正在建图'
  if(s.phase==='boot')return '启动中'
  if(s.phase==='localizing')return '定位中'
  if(!binding.value)return ''
  return s.localized?'已定位':'待定位'
})
const binding=computed(()=>{
  const s=live.value
  return s.map&&s.mapSaved!==false&&s.mapFrame==='map'&&/^[0-9a-f]{64}$/.test(s.mapId)&&s.phase!=='mapping'?
    {kind:'scene',id:ui.scene.id,version:s.mapId,frame:s.mapFrame,name:ui.scene.name}:null
})
const taught=ref(null),repeatLoops=ref(1),backHome=ref(false),routeEdit=ref(''),routeDelete=ref(false)
const planner=ref('Nav2')
const cmu=ref(true)
watch(()=>live.value.networkActive,active=>{if(active)planner.value='Nav2'},{immediate:true})
const startRange=computed(()=>{
  const frame=live.value,first=taught.value?.keys?.[0]
  if(!frame.localized||!first||!frame.position_m||!Number.isFinite(frame.lidarHeight))return null
  const [x,y,z]=frame.position_m
  return Math.hypot(x-first[0],y-first[1],z-frame.lidarHeight-first[2])
})
const locations=computed(()=>{
  const s=live.value,r=s.registration,search=r?.search
  if(!s.localized||!search?.id||!s.pose||!r.alternatePose)return null
  return {id:search.id,poses:[s.pose,r.alternatePose],scores:[search.recovered??search.best,search.alternative]}
})
watch(()=>locations.value?.id,()=>{options.showLocations=false})
function heading(yaw){return Math.round(Math.atan2(Math.sin(yaw),Math.cos(yaw))*180/Math.PI)}
const searchMargin=computed(()=>{
  const search=live.value.registration?.search
  if(!live.value.localized||search?.alternative==null||search.recovered!=null)return null
  return 100*(search.best-search.alternative)
})
async function readTeaching(){
  const id=binding.value?.version
  taught.value=null
  routeEdit.value=''
  routeDelete.value=false
  if(!navigation.value||!id)return
  try{
    const data=await (await fetch('/api/scene-maps',{cache:'no-store'})).json()
    if(binding.value?.version===id)taught.value=data.items.find(item=>item.mapId===id)?.route||null
  }catch{fail('读取示教路线失败')}
}
watch([()=>binding.value?.version,navigation],readTeaching,{immediate:true})
async function manageRoute(op){
  if(await send(op,{mapId:binding.value.version,name:routeEdit.value}))await readTeaching()
}
async function repeatRoute(){
  if(planner.value==='Nav2'){
    const keys=taught.value.keys
    const points=keys.filter((k,i)=>i&& (k[4]!=null||i===keys.length-1||i%Math.ceil(keys.length/14)===0))
    if(backHome.value)points.push(keys[0])
    ui.patrol=points.length>1
    ui.loops=repeatLoops.value
    const stops=points.map(k=>[k[0],k[1],k===keys[0]||k[4]!=null?k[3]:null])
    if(ui.patrol)ui.stops=stops
    else {ui.selected=stops[0];ui.preset='custom'}
    return
  }
  const version=binding.value.version
  const repeat={loops:repeatLoops.value,back:backHome.value}
  if(live.value.active)return send('repeat',repeat)
  if(await send('launch'))session.pending={repeat,version,start:performance.now()}
}
const places=computed(()=>(ui.patrol?ui.stops:[ui.selected]).map(target=>{
  const [x,y,a]=target
  return {x,y,yaw:a===null?null:deg(a),action:'dwell',pointId:target.pointId}
}))
const cycles=computed(()=>ui.patrol?ui.loops:1)
const total=computed(()=>ui.patrol?ui.stops.length*cycles.value:1)
// A detour through the library releases motion but keeps the same mission log.
const result=bench.missionReport??=shallowReactive({record:null})
const history=bench.missionHistory??=missionHistory(saveResult,r=>{result.record=r})
const activity=standalone?null:(bench.simulationActivity??=simulationActivity())
const sourceRecording=()=>recorder.value?.active?recorder.value.summary?.id:undefined
const executing=computed(()=>!playback.replaying&&matchesTask(live.value)&&(
  ['running','starting','braking','paused'].includes(live.value.phase)||
  live.value.phase==='planning'&&live.value.completed>0))
const canLocate=computed(()=>!!binding.value&&online.value&&!lock.value&&!editingLocked.value&&
  ['ready','paused','preview','arrived','blocked'].includes(live.value.phase)&&
  settled(live.value))
function applyPlaces({patrol,points,loops}){
  if(goalLocked.value||!binding.value)return
  const targets=points.map(p=>{
    const target=[p.x,p.y,p.yaw===null?null:p.yaw*Math.PI/180]
    // Keep the point reference attached through reordering. Only the numeric pose goes to Nav2.
    if(p.pointId)target.pointId=p.pointId
    return target
  })
  setPatrol(patrol)
  if(patrol)editStops(targets)
  else {ui.selected=targets[0];ui.preset='custom'}
  ui.loops=loops
}
function pauseSurvey(){
  if((!autoSurvey.value&&live.value.phase!=='boot')||live.value.surveyPaused)return
  act(()=>send('pause'))
}
function clearInputs(){
  const moving=!!watchToken||session.busy
  generation++
  watchToken=null
  session.pending=null
  session.restarting=false
  if(sticks.state.selected!==null)sticks.togglePad()
  if(sticks.state.visible)sticks.toggle()
  controls.clear()
  return moving
}
function switchMode(task){
  if(ui.task===task)return
  if(autoSurvey.value||live.value.phase==='boot')pauseSurvey()
  else access.stop()
  views[ui.task]=ui.space
  ui.task=task
  ui.space=views[task]
  ui.tool='pick'
  ui.feedback=ui.layers=false
  controls.resetSpeeds()
}
function stop(lock){
  if(control.saving)return
  if(autoSurvey.value&&!playback.replaying)return pauseSurvey()
  access.stop(lock)
}
function suspend(){
  if(autoSurvey.value||live.value.phase==='boot')return pauseSurvey()
  if(control.granted||control.waiting||watchToken||session.busy||['running','starting','manual'].includes(live.value.phase))access.stop()
  else access.release()
}
if(route)watch(()=>route.fullPath,()=>{
  if(route.name==='navigation'&&route.query.mode!=='mujoco')switchMode(routeTask())
},{flush:'sync'})
function restart(){
  access.release()
  finishCapture()
  act(async()=>{if(await send('shutdown'))session.restarting=true})
}
function finishCapture(){recorder.value?.stop()}
function remember(frame,first){
  if(first)playback.clip=[]
  playback.clip.push({...frame,map:frame.map||playback.clip.at(-1)?.map})
  if(playback.clip.length>1800)playback.clip.shift()
}
function closeFeedback(){ui.feedback=false;feedbackButton.value.focus()}
const phaseMessage=computed(()=>{
  if(session.notice)return session.notice
  if(switching.value)return '正在等待仿真停止…'
  if(live.value.surveyPaused)return '自动扫描已暂停，已保留进度'
  if(session.restarting)return '正在重置场景…'
  if(scenes.loadingMap)return '正在载入地图…'
  if(scenes.switching)return '正在载入场景…'
  if(control.saving||live.value.saving)return '正在生成栅格地图…'
  if(surveying.value&&!live.value.map)return '等待首张 SLAM 地图…'
  if(playback.replaying)return ''
  if(control.waiting)return '正在确认仿真已停止…'
  if(navigation.value&&stale.value&&!outside.value)return '目标已变化，原路径已失效。'
  if(session.live.note)return session.live.note
  if(movable.value)return session.live.down?'已趴下':''
  if(session.pending&&session.live.phase==='offline')return '正在启动本机仿真…'
  if(session.live.phase==='boot')return `正在启动 ROS 2 和 MuJoCo · ${Math.floor(session.live.age||0)} 秒`
  if(navigation.value&&binding.value&&live.value.active&&!inflight.value&&!live.value.localized)return '定位未就绪，请重新定位'
  if(navigation.value&&(!taught.value||planner.value==='Nav2')&&!goalLocked.value&&outside.value)return '目标超出地图范围，请重新选点'
  return scenes.error
})
const running=computed(()=>live.value.phase==='running')
const lock=computed(()=>switching.value||session.busy||!live.value.phase||!!scenes.switching||!!scenes.loadingMap)
const mine=computed(()=>ui.scene.id!==arena.id)
const sceneTargetsNow=computed(()=>sceneTargets(ui.scene.missing?arena:ui.scene))
const editingLocked=computed(()=>control.granted||!!control.waiting||!!control.confirmation)
const goalLocked=computed(()=>!binding.value||playback.replaying||editingLocked.value||running.value||!!session.pending||inflight.value||lock.value||session.restarting)
const boxLocked=computed(()=>!navigation.value||editingLocked.value||lock.value||!online.value||inflight.value||live.value.phase==='arrived')
function inMap([x,y]){
  const g=live.value.map
  const i=Math.floor((x-g.x)/g.res),j=Math.floor((y-g.y)/g.res)
  return i>=0&&j>=0&&i<g.w&&j<g.h
}
const outside=computed(()=>!!binding.value&&!(ui.patrol?ui.stops:[ui.selected]).every(inMap))
const planLocked=computed(()=>goalLocked.value||outside.value||live.value.active&&!live.value.localized||ui.scene.missing||session.failed||live.value.phase==='manual'||ui.patrol&&ui.stops.length<2)
const resumable=computed(()=>{
  const s=live.value
  const retry=s.phase==='blocked'&&s.goal&&planner.value==='Nav2'&&!s.scanPlanner
  return (retry||['preview','paused'].includes(s.phase))&&matchesTask(s)
})
const stale=computed(()=>['preview','paused'].includes(live.value.phase)&&!!live.value.goal&&!resumable.value)
const goLocked=computed(()=>running.value?!!control.waiting||playback.replaying:
  planLocked.value||planner.value!=='Nav2'&&!resumable.value)
const goLabel=computed(()=>{
  if(running.value)return '暂停'
  const task=patrol.value?'巡检':'导航'
  if(resumable.value&&live.value.phase==='blocked')return patrol.value?'重试当前站':'重试导航'
  if(resumable.value&&live.value.phase==='paused')return returning.value?'返回任务':'继续'+task
  return '开始'+task
})
const canReplayClip=computed(()=>!recorder.value?.active&&!playback.replaying&&playback.clip.length&&
  (!live.value.active||['unmapped','ready','paused','arrived','blocked'].includes(live.value.phase)))
const ended=computed(()=>!playback.playing&&playback.cursor===playback.recording?.length-1)
const source=computed(()=>{
  if(session.failed)return '连接中断'
  if(playback.replaying)return (playback.recording===playback.clip?'本次回放':'实录回放')+' · '+(playback.playing?'播放中':ended.value?'已结束':'已暂停')
  if(session.live.active)return session.live.phase==='mapping'?'实时建图':localScan.value&&!space.value?'激光预览 · 里程计':'实时仿真'
  return session.live.map?(session.live.mapSaved?'已保存的地图':'当前地图'):'场景预览'
})
const metricsVisible=computed(()=>playback.replaying||session.live.active&&session.live.phase!=='boot')
const savedCloud=ref(null)
watch(()=>live.value.mapId,async(id,_,cleanup)=>{
  savedCloud.value=null
  if(!id)return
  const controller=new AbortController()
  cleanup(()=>controller.abort())
  try{
    const response=await fetch('/api/scene-maps/'+id+'?format=xyz',{signal:controller.signal})
    if(!response.ok)return
    const points=new Float32Array(await response.arrayBuffer())
    if(!controller.signal.aborted)savedCloud.value={id,points}
  }catch(e){if(!controller.signal.aborted)fail('无法读取三维地图')}
},{immediate:true})
const current=computed(()=>{
  if(playback.replaying)return playback.recording[playback.cursor]
  const shown=session.shown
  const s=savedCloud.value&&shown.mapId===savedCloud.value.id?{...shown,cloud:savedCloud.value.points}:shown
  if(navigation.value&&taught.value&&(!s.scanPlanner||!s.goal))return {...s,reference:taught.value.keys}
  if(!navigation.value||matchesTask(s))return s
  return {...s,path:[],arc:[],candidates:[],waypoint_index:null,completed:0,route_ids:[]}
})
const localScan=computed(()=>!!(!current.value.map&&current.value.scan?.length&&current.value.pose))
const overview=computed(()=>!!ui.heights&&!current.value.active&&(!current.value.map||options.showTerrain))
const phaseLabel=computed(()=>{
  const phase=current.value.phase
  if(navigation.value&&!playback.replaying&&stale.value&&phase==='preview')return '待开始'
  const label=phase==='arrived'&&current.value.nearby?.length?'含就近停靠':phases[phase]
  return (playback.replaying?'回放 · ':'')+(label||'—')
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
const names=ref([])
const completed=computed(()=>current.value.phase==='arrived'&&!patrol.value&&matchesTask(current.value)?1:current.value.completed||0)
const roundProgress=computed(()=>completed.value-((current.value.loop||1)-1)*stops.value.length)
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
  if(s.phase==='mapping'||(!navigation.value||!binding.value)&&!playback.replaying)return null
  if(s.scanPlanner&&s.goal)return s.goal
  if(patrol.value)return stops.value[Math.max(0,activeStop.value)]||null
  return playback.replaying?singleGoal(s)||(playback.recording===playback.clip?null:sceneTargetsNow.value.selected):ui.selected
})
watch([current,goal,()=>ui.space,()=>ui.world,stops,patrol,goalLocked,options,capture],([s,target,space,scene],[prev,oldGoal,oldSpace,oldScene])=>{
  if(!s.phase)return
  const swap=scene&&(scene!==oldScene||space!==oldSpace||!prev?.phase)
  if(swap){
    stage.value.prepend(space?scene.canvas:mapCanvas.value)
    inset.value.prepend(space?mapCanvas.value:scene.canvas)
    scene.toggle()
    ui.layers=false
  }
  mapper.update(s,target,patrol.value&&target?stops.value:[],!space&&navigation.value&&!goalLocked.value)
  scene?.update(s,target,swap||target!==oldGoal&&!playback.replaying||playback.replaying&&!playback.playing)
},{flush:'post'})
function fail(msg){session.notice=msg;session.pending=null}
async function send(op,params={}){
  if(session.busy||signal.aborted)return false
  // A running pre-upgrade supervisor may start moving on an ordinary launch.
  if(['launch','survey','rebuild'].includes(op)&&typeof live.value.localized!=='boolean'){
    fail('仿真服务版本过旧，请重启本机工作台')
    return false
  }
  if(['plan','patrol','go','resume'].includes(op)&&!autoSurvey.value&&(!binding.value||!live.value.localized)){
    fail('请先选择兼容地图并完成定位')
    return false
  }
  if(['mode','store_map','rebuild','survey','load_map','launch'].includes(op))session.notice=''
  const ticket=generation
  const {run,revision}=session.live
  const taskBinding=binding.value
  const linked=['repeat','plan','patrol','go','resume','relocalize'].includes(op)&&taskBinding
  if(op==='launch'&&navigation.value&&planner.value==='Nav2'&&cmu.value)params={...params,cmu:true}
  if(op==='go')params={...params,planner:planner.value==='Nav2'?'nav2':'scan'}
  const command=linked?{mapId:taskBinding.version,mapFrame:taskBinding.frame,...params}:params
  session.busy=true
  try{
    const response=await fetch('/api/control',{method:'POST',headers:{'Content-Type':'application/json'},
      signal:AbortSignal.any([signal,AbortSignal.timeout(2500)]),body:JSON.stringify({op,run,revision,sent_ms:Date.now(),...command})})
    const data=await response.json()
    if(!response.ok)throw Error(data.error||'操作被拒绝')
    if(data.revision!=null&&session.live.run===run&&data.revision>session.live.revision)session.live.revision=data.revision
    if(signal.aborted)return false
    // A quick stop can revoke the controls before the drive acknowledgement arrives.
    // Keep its receipt in the same run, without restoring the cancelled watch token.
    if(ticket===generation||op==='drive'&&live.value.active&&live.value.run===run)
      activity?.accepted(op,command,live.value,ui.scene,sourceRecording())
    if(ticket!==generation)return false
    if(op==='go'||(op==='resume'&&!autoSurvey.value)){
      result.record=null
      // The direct-start receipt may still carry the previous task's final frame.
      const initial=op==='go'&&('x' in params||params.waypoints)
        ?{...live.value,completed:0,path:[],waypoints:params.waypoints}:live.value
      history.begin(initial,taskBinding,ui.patrol?ui.route:null,total.value,sourceRecording())
    }
    if(op==='cancel')history.finish('cancelled')
    if(op==='shutdown')history.finish('interrupted','已结束仿真')
    if(op==='plan'||op==='patrol'){
      result.record=null
      history.finish('cancelled','已重新规划')
    }
    if(op!=='crate'&&op!=='store_map')watchToken=data.watch??null
    if(watchToken)poll()
    return true
  }catch(e){
    if(ticket===generation&&!signal.aborted){
      if(op==='drive')access.release()
      fail(e.message)
    }
    return false
  }
  finally{session.busy=false}
}
let queue=Promise.resolve()
function act(task){
  const ticket=generation
  queue=queue.then(async()=>{
    while(session.busy&&!signal.aborted&&ticket===generation)await new Promise(r=>setTimeout(r,15))
    if(signal.aborted||ticket!==generation)return
    session.notice=''
    await task()
  }).catch(e=>{if(ticket===generation)fail(e.message)})
}
function plan(execute=false){
  if(planLocked.value)return
  leave()
  const pose=([x,y,a])=>({x,y,yaw:a===null?null:Math.atan2(Math.sin(a),Math.cos(a))*180/Math.PI})
  const target=ui.patrol?{waypoints:ui.stops.map(pose),loops:ui.loops}:pose(ui.selected)
  const version=binding.value?.version
  const {run,revision,phase}=live.value
  act(async()=>{
    if(binding.value?.version!==version||live.value.run!==run||live.value.revision!==revision||live.value.phase!==phase)return
    if(!session.live.active){
      if(!await send('launch'))return
      session.pending={target,version,execute,start:performance.now()}
    }else await submit(target,execute)
  })
}
function go(){
  if(goLocked.value)return
  if(running.value)return access.stop()
  if(returning.value&&live.value.phase==='paused')return access.ask()
  if(!resumable.value)return plan(true)
  const {run,revision,phase}=live.value
  act(()=>{
    if(goLocked.value||live.value.run!==run||live.value.revision!==revision||live.value.phase!==phase)return
    return send(phase==='preview'?'go':'resume')
  })
}
function submit(target,execute){
  session.pending=null
  control.returnRun=null
  if(execute){
    if(control.granted||document.hidden||planner.value!=='Nav2')return fail('已取消启动，请确认控制权和规划器后重试')
    return send('go',target)
  }
  return send(target.waypoints?'patrol':'plan',options.showCandidates?{...target,candidates:true}:target)
}
function advance(){
  if(!session.pending||session.busy)return
  if(session.live.phase==='error'||performance.now()-session.pending.start>180000){
    fail('任务未启动，请检查仿真环境状态');return
  }
  if(session.live.phase==='unmapped')return fail('未载入兼容地图，请重新选择。')
  if(session.live.phase==='ready'&&session.live.localized&&navigation.value){
    if(session.pending.version&&session.pending.version!==binding.value?.version)
      return fail('地图已变化，请重新选择目标。')
    if(session.pending.repeat){
      const {repeat}=session.pending
      session.pending=null
      if(!control.granted&&!document.hidden)return send('repeat',repeat)
      return fail('已取消自动启动，请确认控制权并重新开始巡检')
    }
    submit(session.pending.target,session.pending.execute)
  }
}
let firstState
const switchPrompt=useTemplateRef('switchPrompt')
function pickScene(scene,name){
  return pickResource({scene,name})
}
async function pickResource(target){
  if(!live.value.phase)await firstState
  if(signal.aborted)return
  const s=live.value
  if(target.scene===ui.scene.id||target.mapId&&target.mapId===s.mapId)return
  if(target.scene&&!scenes.items.some(item=>item.id===target.scene))return fail('该场景尚未安装')
  if(target.mapId&&!/^[a-f0-9]{64}$/.test(target.mapId))return fail('地图版本无效')
  if(switching.value||scenes.switching||scenes.loadingMap||session.restarting||session.failed||
     s.saving||control.saving||control.waiting?.intent==='save'||!s.phase||s.phase==='stopping'||
     !target.scene&&['boot','localizing'].includes(s.phase)){
    session.notice='仿真状态尚未就绪，请稍后重新选择'
    return
  }
  const {op,prompt}=switchPlan(target,s,{manual:control.granted,recording:recorder.value?.active,
    replaying:playback.replaying,pending:session.pending})
  const {run,revision,mapId}=s
  if(!prompt&&session.busy){session.notice='请等待当前操作完成';return}
  if(prompt){
    const canStop=s.active&&(control.granted||!settled(s)||autoSurvey.value||['planning','starting','running'].includes(s.phase))
    const accepted=await switchPrompt.value.ask({...prompt,stop:canStop?()=>stop(true):null})
    if(!accepted||signal.aborted)return
    const latest=live.value
    if(run!==latest.run||revision!==latest.revision||mapId!==latest.mapId||s.scene!==latest.scene||
       s.active!==latest.active||latest.saving||lock.value||session.failed){
      session.notice='仿真状态已变化，请重新选择'
      return
    }
  }
  access.release()
  finishCapture()
  if(playback.replaying)leave()
  session.notice=''
  const ticket=generation
  if(op){
    switching.value=true
    try{
      if(!await send(op)||ticket!==generation)return
      const request={op,run,mapId,frame:live.value.frame,revision:live.value.revision}
      const deadline=performance.now()+16000
      while(!switchReady(request,live.value)){
        if(performance.now()>deadline)throw Error('未确认停止，请检查仿真状态后重试')
        await new Promise(resolve=>setTimeout(resolve,60))
        if(signal.aborted||ticket!==generation)return
      }
    }catch(e){return fail(e.message)}
    finally{switching.value=false}
  }
  if(target.url)return bench.open(target.url)
  if(target.scene){
    scenes.switching=target.scene
    if(!await send('scene',{scene:target.scene}))scenes.switching=''
    else{
      if(target.version)requestedMap={scene:target.scene,version:target.version}
      poll()
    }
  }else{
    scenes.loadingMap=target.mapId
    if(!await send('load_map',{mapId:target.mapId,mapFrame:'map'}))scenes.loadingMap=''
    else poll()
  }
}
function openCapture(){
  if(standalone)switchMode('capture')
  else bench.open(bench.links.collect)
}
// Apply a world change only when the supervisor confirms it. Another tab may
// switch scenes while this tab still holds a preview or a local patrol draft.
function adoptScene(next,initial){
  const id=next.scene||arena.id
  const scene=sceneFor(scenes.items,next)||{id,name:id,missing:true}
  const changed=!initial||id!==(draft?.scene||arena.id)||scene.version!==draft?.version
  ui.scene=scene
  result.record=null
  ui.floor=ui.heights=null
  options.showTerrain=false
  if(changed){
    access.release()
    finishCapture()
    control.returnRun=null
    session.notice=''
    playback.loading?.abort()
    playback.loading=null
    playback.replaying=playback.playing=false
    playback.recording=playback.demo=recordingId=null
    playback.clip=[]
    const {selected,preset}=sceneTargetsNow.value
    Object.assign(ui,{stops:[],patrol:false,route:null,loops:1,tool:'pick',cursor:'map · m',lens:'follow',
      space:!navigation.value||id!==arena.id,selected,preset})
    ui.yaw=ui.selected[2]==null?'':deg(ui.selected[2])
    mapper.fit()
  }
  if(next.active&&next.goal&&(changed||!draft))restoreTask(next)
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
    if(next.run===session.live.run&&next.revision<session.live.revision)return
    const initial=!session.live.phase
    const switched=initial||session.live.scene!==next.scene||session.live.sceneVersion!==next.sceneVersion
    if(switched)adoptScene(next,initial)
    else if(next.active&&next.goal&&next.phase==='running'&&!matchesTask(next))restoreTask(next)
    if(scenes.switching&&!session.busy){
      if(scenes.switching!==ui.scene.id)fail('场景已变化，请重新选择')
      scenes.switching=''
    }
    if(!switched&&session.live.active&&session.live.run!==next.run)access.release()
    if(scenes.loadingMap&&!session.busy&&next.phase!=='boot'){
      if(next.mapId!==scenes.loadingMap&&next.phase!=='localizing')fail(next.note||'未载入指定地图，请重新选择')
      if(next.phase!=='localizing'||next.mapId===scenes.loadingMap)scenes.loadingMap=''
    }
    if(recorder.value?.active)sample(next,session.live)
    if(next.active){
      options.showTerrain=false
      playback.loading?.abort()
    }
    if(lastMap&&(next.mapId&&lastMap!==next.mapId||['mapping','unmapped'].includes(next.phase))){
      const custom=ui.stops.length||ui.preset==='custom'
      ui.stops=[];ui.patrol=false;ui.loops=1;ui.route=null
      ui.selected=sceneTargetsNow.value.selected;ui.preset=sceneTargetsNow.value.preset
      control.returnRun=null
      if(custom&&navigation.value)session.notice='地图已更新，旧版目标已清除'
      mapper.fit()
    }
    if(!['boot','stopping','localizing'].includes(next.phase))lastMap=next.mapId
    const previousPhase=session.live.phase
    session.live=next
    if(requestedMap&&!scenes.switching&&!session.busy){
      const {scene,version}=requestedMap
      requestedMap=null
      if(scene===ui.scene.id&&navigation.value)pickResource({mapId:version,name:version.slice(0,7)})
    }
    bench.simulationActive=!!next.active
    history.observe(next,sourceRecording())
    activity?.observe(next,ui.scene,sourceRecording())
    if(session.restarting&&!session.live.active&&!session.busy){
      session.restarting=false
      if(next.phase==='offline')await send('launch')
    }
    if(!next.active||next.phase==='error'||(previousPhase!==next.phase&&['arrived','blocked'].includes(next.phase)))watchToken=null
    if(session.live.phase==='mapping'||(recordingId&&session.live.id&&session.live.id!==recordingId)){
      if(playback.replaying)leave()
      playback.demo=null;recordingId=null
    }
    if(session.failed)session.notice=''
    session.failed=session.live.active&&session.live.phase!=='boot'&&session.live.phase!=='stopping'&&session.live.age>4
    if(session.failed){access.release();fail('仿真反馈已过期');return}
    access.observe()
    if(session.live.active&&playback.replaying&&(playback.recording!==playback.clip||!['unmapped','ready','paused','arrived','blocked'].includes(session.live.phase)))leave()
    if(!playback.replaying){
      const key=[next.scene,next.sceneVersion,next.run,next.revision,next.mapId,next.frame,next.phase,next.note,next.waypoint_index,next.completed].join('/')
      if(key!==latestFrame){
        latestFrame=key
        sample(session.live,switched?null:session.shown)
        session.shown=session.live
      }
      advance()
    }
  }catch(e){
    if(signal.aborted)return
    session.failed=true
    access.release()
    fail('服务已断开，请检查本机导航进程')
  }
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
  if(!navigation.value||playback.replaying||goalLocked.value||!session.shown.map)return
  const [x,y]=goal
  if(!inMap(goal)){
    fail('请在地图范围内选点');return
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
  options.showTerrain=false
  access.release()
  session.notice=''
  if(frames===playback.clip&&frames[0].elapsed){
    const offset=frames[0].elapsed
    for(const frame of frames)frame.elapsed-=offset
  }
  playback.recording=frames
  playback.navStart=start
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
  access.release();finishCapture();leave()
  act(()=>send('shutdown'))
}
function cancel(){access.release();if(session.live.goal)act(()=>send('cancel'))}
function chooseGoal(e){
  ui.preset=e.target.value
  leave();session.notice=''
  if(e.target.value!=='custom'){
    const [x,y,a]=e.target.value.split(',').map(Number)
    ui.selected=[x,y,a*Math.PI/180]
  }
}
// Keep draft input independent from incoming 10 Hz telemetry.
watch(()=>ui.selected,goal=>ui.yaw=goal[2]==null?'':deg(goal[2]))
function changeYaw(e){
  leave()
  if(!e.target.value&&!e.target.validity.badInput){
    ui.selected=[ui.selected[0],ui.selected[1],null]
    return
  }
  const a=e.target.valueAsNumber
  if(!Number.isFinite(a)||Math.abs(a)>180){ui.yaw=ui.selected[2]==null?'':deg(ui.selected[2]);fail('朝向范围 −180° 到 180°');return}
  ui.selected=[ui.selected[0],ui.selected[1],Math.round(a)*Math.PI/180]
}
const controls=useTeleop({ui,config,act,signal,available:()=>movable.value,
  device:useSimulationModes(live,movable,send),
  drive:params=>send('drive',live.value.sport?params:{...params,gait:live.value.gait||'trot'}),stop,suspend
})
const sticks=useSticks({set:controls.steer,ready:()=>movable.value&&!controls.keys.size})
const gamepadLabel=computed(()=>sticks.state.selected===null?'启用手柄':'停用手柄')
watch(()=>ui.lens,()=>ui.world?.draw())
let timer
onMounted(async()=>{
  mapper=chart(mapCanvas.value,ui,options,point,obstacle)
  import('../renderers/world.js').then(m=>m.world(signal,ui,inset.value,stage.value)).then(w=>{
    if(signal.aborted)w.dispose()
    else ui.world=w
  }).catch(()=>{ui.modelHint='三维模型不可用，二维地图仍可操作'})
  firstState=sceneCatalog(signal)
    .then(items=>{scenes.items=items})
    .catch(()=>{scenes.error='场景目录读取失败，请刷新重试'})
    .then(()=>{if(!signal.aborted)return poll()})
  await firstState
  if(signal.aborted)return
  timer=setInterval(poll,100)
  if(bench.requestedScene){
    const {requestedScene:id,requestedMapId:version}=bench
    bench.requestedScene=bench.requestedMapId=''
    if(id!==ui.scene.id)pickResource({scene:id,name:scenes.items.find(s=>s.id===id)?.name,version})
    else if(version)pickResource({mapId:version,name:version.slice(0,7)})
  }
})
// Mine recordings contain large costmap sequences. Only request them when the
// operator chooses playback, independently of loading the 3D preview.
async function playDemo(){
  if(playback.loading||live.value.active)return
  const snapshot=live.value
  const run=()=>replay(playback.demo,capture.value?0:Math.max(0,playback.demo.findIndex(s=>s.phase!=='mapping')))
  if(playback.demo)return run()
  const request=playback.loading=new AbortController()
  const task=AbortSignal.any([signal,request.signal])
  try{
    const response=await fetch('/api/replay',{signal:task})
    if(!response.ok)throw Error('实录不可用，请检查地图版本')
    const doc=await response.json()
    if(task.aborted||snapshot.scene!==live.value.scene||live.value.active||playback.replaying)return
    if(live.value.id&&live.value.id!==doc.id||mine.value&&doc.sceneVersion!==snapshot.sceneVersion)
      throw Error('实录与当前场景或地图版本不匹配')
    function expand(frames,layers,offset){
      let start
      return frames.map(f=>{
        for(const k of ['map','local','global'])if(f[k])layers[k]=f[k]
        if(!layers.map)return null
        start??=f.t
        return {...layers,...f,scene:snapshot.scene,sceneVersion:snapshot.sceneVersion,elapsed:offset+f.t-start}
      }).filter(Boolean)
    }
    const survey=expand(doc.survey||[],{},0)
    const nav=expand(doc.frames,session.live.id===doc.id?{map:session.live.map}:{},survey.length?survey.at(-1).elapsed+.4:0)
    recordingId=doc.id
    if(!nav.length)throw Error('缺少导航实录')
    playback.demo=[...survey,...nav]
    playback.demo.forEach((s,i)=>sample(s,playback.demo[i-1]))
    run()
  }catch(e){if(!task.aborted)fail(e.message)}
  finally{if(playback.loading===request)playback.loading=null}
}
function releasePage(event){
  const {run,revision,phase,active}=session.live
  const released=access.release()
  if(active&&((autoSurvey.value||phase==='boot')&&!session.live.surveyPaused||
      released&&(surveying.value||!['boot','mapping','localizing','stopping','error'].includes(phase)))){
    fetch('/api/control',{method:'POST',headers:{'Content-Type':'application/json'},keepalive:true,
      body:JSON.stringify({op:'pause',run,revision,sent_ms:Date.now()})}).catch(()=>{})
  }
  if(event)activity?.close()
  else activity?.leave(session.live)
}
window.addEventListener('pagehide',releasePage,{signal})
onBeforeUnmount(()=>{
  const {patrol,stops,preset,selected,yaw,lens,loops,route}=ui
  views[ui.task]=ui.space
  bench.simulationDraft={scene:ui.scene.id,version:ui.scene.version,views,
    mapVersion:live.value.mapId,edit:{patrol,stops,preset,selected,yaw,lens,loops,route},returnRun:control.returnRun}
  releasePage()
  clearInterval(timer)
  lifetime.abort()
  ui.world?.dispose()
})

const space=computed(()=>ui.space&&!!ui.world)
const metrics=computed(()=>readings(current.value))
const feedback=computed(()=>joints(current.value))
const permission=computed(()=>{
  if(session.failed)return '反馈中断'
  if(playback.replaying)return '只读回放'
  if(control.waiting)return '等待停止'
  if(control.granted)return navigation.value?'人工接管中':'仿真控制已启用'
  if(running.value)return patrol.value?'自动巡检中':'自主导航中'
  return '控制已锁定'
})
const remaining=computed(()=>patrol.value?'第 '+(live.value.loop||1)+' 圈 · 剩余 '+Math.max(0,total.value-completed.value)+' 站':
  '目标 '+xy(ui.selected))
const archive=computed(()=>{
  const last=recorder.value?.summary
  return last&&playback.clip.length&&last.scene===live.value.scene&&last.version===live.value.sceneVersion?last:null
})
const surveyDuration=ref(null)
let surveyStart=0
watch(live,(s,last)=>{
  if(s.scene!==last.scene||s.run!==last.run)surveyDuration.value=null
  if(s.phase==='mapping'&&Number.isFinite(s.t)){
    if(last.phase!=='mapping')surveyStart=s.t
    surveyDuration.value=s.t-surveyStart
  }
})
const survey=computed(()=>{
  const {map,scan,maps,registrations,travel,elapsed,phase}=current.value
  const ranges=scan?.filter(laserHit)||[]
  const mapping=phase==='mapping'
  const recording=archive.value
  const duration=playback.replaying?elapsed:recorder.value?.active?recording?.duration:surveyDuration.value??recording?.duration
  return [
    [playback.replaying?'回放时长':mapping&&!recorder.value?.active?'建图时长':'采集时长',
      Number.isFinite(duration)?n(duration,1)+' s':'—'],
    ['激光回波',scan?.length?ranges.length+' / '+scan.length:'—'],
    ['最近距离',ranges.length?n(Math.min(...ranges))+' m':'—'],
    ['行程',Number.isFinite(travel)?n(travel)+' m':'—'],
    ['占据栅格',map?map.w+' × '+map.h:'—'],
    mapping?['地图更新',maps!=null?maps+' 次':'—']:
      ['点云配准',registrations!=null?registrations+' 次':'—']
  ]
})
function readings(s){
  return [
    ['speed','线速度 · m/s',n(s.speed)],['spin','角速度 · rad/s',n(s.yaw_rate)],
    ['travel','行程 · m',n(s.travel)],['registrations','点云配准 · 次',s.registrations??'—'],
    ['contacts','碰撞接触',s.contacts??'—'],['clock','仿真时间 · s',n(s.t,1)]
  ]
}

function joints(s){
  if(!s.motion)return {sensor:'',legs:{}}
  const {joints,height}=posture(s)
  const ranges=s.scan?.filter(laserHit)||[]
  const distance=ranges.length?n(Math.min(...ranges)):'—'
  const legs={}
  for(const [i,leg] of ['右前','左前','右后','左后'].entries()){
    legs[leg]=joints.slice(i*3,i*3+3).map(v=>n(v*180/Math.PI,1)+'°').join(' / ')
  }
  return {legs,sensor:'髋 / 大腿 / 小腿　腿部高度 '+n(height*100,1)+' cm　最近激光 '+distance+' m'}
}
</script>

<template>
  <div class="simDesk" :data-task="ui.task" :data-scene="ui.scene.id">
    <SwitchPrompt ref="switchPrompt"/>
    <NavigationMap v-if="navigation&&!standalone" :scene="ui.scene" :version="binding?.version" :state="locationStatus" :registration="live.registration"
                   :map-name="live.mapName" :resolution="live.map?.res" @pick="pickResource"/>
    <Teleport defer to="#simActions">
    <div class="simActions">
      <div id="operateSession"></div>
      <span id="simPermission" :hidden="navigation&&playback.replaying&&!standalone" role="status" :data-granted="control.granted">{{permission}}</span>
      <button v-if="!live.active&&!playback.replaying&&!session.restarting" :class="{primary:!capture}" id="launch"
              :disabled="lock||ui.scene.missing||session.failed||!!session.pending" @click="act(()=>send('launch'))">启动仿真</button>
      <Teleport defer to="#surveyAccess" :disabled="!capture">
      <template v-if="live.active||playback.replaying||session.restarting">
      <button v-if="manual" id="simEnable" :disabled="!control.granted&&(!canEnable||lock)"
              :aria-pressed="control.granted" @click="control.granted?access.stop():access.enable()">
        {{control.granted?'锁定控制':running?'暂停并接管':'启用仿真控制'}}
      </button>
      <button v-else-if="!playback.replaying" id="takeover" :disabled="!canEnable||lock||live.goal&&!matchesTask(live)"
              @click="access.enable" title="先暂停，确认停止后在本页接管">{{live.goal?'人工接管':'启用仿真控制'}}</button>
      </template>
      </Teleport>
      <button v-if="!capture&&autoSurvey&&live.surveyPaused" id="resumeSurvey" :disabled="lock" @click="act(()=>send('resume'))">继续扫描</button>
      <button id="simStop" :disabled="!!control.saving||!!live.surveyPaused||!online&&!session.pending&&!autoSurvey" @click="stop(false)"
              :title="autoSurvey?'暂停自动扫描，保留当前进度':'空格停止移动，Esc 停止并锁定控制'">
        <i></i>{{autoSurvey?'暂停扫描':'停止'}}
      </button>
    </div>
    </Teleport>
    <div class="simModes" :hidden="!standalone">
      <SimulationTabs v-if="standalone" standalone :task="ui.task" @switch="switchMode"/>
      <Teleport defer to="#simSceneChoice" :disabled="standalone">
        <SceneChoice :items="scenes.items" :active="ui.scene.id" @pick="pickScene"/>
      </Teleport>
      <Teleport defer to="#surveyTools" :disabled="standalone&&!floating">
      <MapViewTools class="viewOptions" :space="space" :wide="standalone&&!floating" :disable3d="!ui.world"
                    :follow="options.followMap" :disable-follow="!current.map||!current.pose||!!overview"
                    :layers="ui.layers" @update:space="ui.space=$event" @toggle-follow="options.followMap=!options.followMap"
                    @toggle-layers="ui.layers=!ui.layers">
        <template v-if="space||standalone&&!floating" #lens>
          <select id="lens" v-model="ui.lens" :disabled="!ui.world" aria-label="三维视角">
            <option value="follow">跟随</option><option value="free">自由</option>
            <option value="top">俯视</option><option value="first">第一人称</option>
          </select>
        </template>
        <button v-if="space&&(floating||!standalone)" id="resetView" aria-label="重置视角" title="重置视角" @click="ui.lens='follow';ui.world.reset()">
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6"/></svg>
        </button>
        <button v-if="floating" id="toggleInset" aria-label="副视图" title="副视图" :aria-pressed="ui.inset" @click="ui.inset=!ui.inset">
          <svg viewBox="0 0 24 24" aria-hidden="true"><rect x="2" y="4" width="20" height="16" rx="3"/><rect x="12" y="11" width="7" height="6" rx="1"/></svg>
        </button>
      </MapViewTools>
      </Teleport>
      <Teleport defer :to="navigation?'#taskArchive':'#operateRecord'" :disabled="standalone&&!floating">
      <div class="recordTools" :hidden="capture">
        <SimulationRecorder ref="recorder" v-model:full="fullRecording" :mode="manual&&(live.phase!=='mapping'||surveying)?'manual':'auto'" :frame="live"
                          :capture="capture" :available="recordable" @sample="remember"/>
        <Teleport defer to="#surveyRecent" :disabled="!capture">
          <button id="recent" :hidden="capture&&!canReplayClip" aria-label="本次回放" title="本次回放" :disabled="!canReplayClip||editingLocked||lock" @click="replay(playback.clip,0)"><svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><path d="m10 8 6 4-6 4Z"/></svg><span>本次回放</span></button>
        </Teleport>
      </div>
      </Teleport>
      <Teleport defer :to="navigation?'#taskSession':'#operateSession'" :disabled="standalone&&!floating">
      <div class="viewOptions">
        <button id="restart" :hidden="!live.active||playback.replaying||capture&&inflight" :disabled="lock||session.restarting||inflight||running||!!control.granted" @click="restart()"><svg aria-hidden="true" viewBox="0 0 24 24"><path d="M3 4v6h6M3 10a9 9 0 1 1 2 8"/></svg>重置场景</button>
        <button id="power" class="subtle" :hidden="!live.active" :disabled="lock||live.phase==='stopping'||!!control.saving" @click="shutdown">{{live.phase==='mapping'?'放弃并结束仿真':'结束仿真'}}</button>
      </div>
      </Teleport>
    </div>
    <div class="board">
      <article class="stage">
        <div id="view" ref="stage">
          <canvas id="map" ref="mapCanvas" :data-tool="ui.tool==='pick'&&(manual||goalLocked)?'pan':ui.tool" :aria-label="manual?'SLAM 占据栅格，拖动平移，滚轮缩放':'SLAM 占据栅格。点击选目标，拖动设置朝向，滚轮缩放'"></canvas>
          <div id="surveyInset"></div>
          <div id="surveyTools" :hidden="standalone&&!floating"></div>
          <div class="stageBadge" :hidden="!live.active&&!current.map&&!space&&!overview&&!playback.replaying"><span id="source" :data-live="!!live.active&&!session.failed&&!playback.replaying" v-text="overview&&!space?'地形预览':source"></span>
            <small v-if="current.simBase">{{current.simBase}}</small>
            <small v-if="current.localization">{{current.localization}}</small>
          </div>
          <div id="layerMenu" class="mapLayerMenu" :hidden="!ui.layers">
            <label v-if="mine&&current.map&&ui.heights&&!live.active&&!playback.replaying">
              <input type="checkbox" id="showTerrain" v-model="options.showTerrain">预览完整地形
            </label>
            <label><input type="checkbox" id="showLaser" v-model="options.showLaser">激光回波</label>
            <label v-if="capture&&space"><input type="checkbox" id="showHistory" v-model="options.showHistory" :disabled="!live.active&&!playback.replaying">累计激光回波</label>
            <label v-if="capture&&space&&(!mine||live.active||playback.replaying)"><input type="checkbox" id="showModel" v-model="options.showModel" :disabled="!current.scan?.length">叠加场景模型</label>
            <label v-if="navigation"><input type="checkbox" id="showPlan" v-model="options.showPlan">计划路径</label>
            <label><input type="checkbox" id="showTrail" v-model="options.showTrail">实际轨迹</label>
            <label v-if="floating&&space"><input type="checkbox" id="showRobot" v-model="options.showRobot" :disabled="ui.lens==='first'">机器人位置</label>
            <template v-if="!navigation&&(!capture||!space)">
              <label><input type="checkbox" id="showGlobal" v-model="options.showGlobal">全局代价地图</label>
              <label><input type="checkbox" id="showLocal" v-model="options.showLocal">局部代价地图</label>
            </template>
          </div>
          <div id="mapTools" class="mapZoom" role="group" aria-label="地图操作" :hidden="space||!current.map||overview">
            <button id="pick" :hidden="manual" :aria-pressed="ui.tool==='pick'" @click="ui.tool='pick'"  title="选择目标" aria-label="选择目标"><svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="7"/><path d="M12 1v6m0 10v6M1 12h6m10 0h6"/></svg></button>
            <button id="pan" :aria-pressed="manual||ui.tool==='pan'" @click="ui.tool='pan'"  title="平移" aria-label="平移"><svg viewBox="0 0 24 24"><path d="M2 12h20M12 2v20M5 9l-3 3 3 3m14-6 3 3-3 3M9 5l3-3 3 3M9 19l3 3 3-3"/></svg></button>
            <button id="box" :hidden="manual" :aria-pressed="ui.tool==='box'" @click="ui.tool='box'"  :disabled="boxLocked" title="放置临时障碍" aria-label="放置临时障碍"><svg viewBox="0 0 24 24"><path d="m12 2 9 5v10l-9 5-9-5V7zM3 7l9 5 9-5M12 12v10"/></svg></button>
            <button id="plus" @click="mapper.magnify(1.25)" title="放大" aria-label="放大">+</button><button id="minus" @click="mapper.magnify(.8)" title="缩小" aria-label="缩小">−</button>
            <button id="fit" @click="mapper.fit()" title="视图复位" aria-label="视图复位"><svg viewBox="0 0 24 24"><path d="M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6"/></svg></button>
          </div>
          <div id="empty" :hidden="space?!!current.truth:!!current.map||localScan||overview">{{session.failed?'仿真反馈不可用':space?live.active?'等待激光扫描…':'启动仿真后显示激光扫描':live.phase==='mapping'?'等待栅格地图…':'尚无地图'}}</div>
          <div v-if="mine&&Number.isFinite(current.ground)" id="terrainReadout">
            地面 {{n(current.ground)}} m · 坡度 {{n(Math.atan(Math.hypot(...(current.slope||[])))*180/Math.PI,1)}}°
          </div>
          <div id="simSticks" v-show="sticks.state.visible">
            <div v-for="i in [0,1]" :key="i" :data-stick="i" @pointerdown="sticks.start" @pointermove="sticks.move"
                 @pointerup="sticks.end" @pointercancel="sticks.lost" @lostpointercapture="sticks.lost" @contextmenu.prevent>
              <span></span><b>{{i?'转向':'移动'}}</b>
            </div>
          </div>
        </div>
        <Teleport defer to="#navLegend" :disabled="!navigation">
          <div class="legend" :hidden="capture||!navigation&&space||!current.map&&!overview">
            <span class="robot">机身</span><span v-if="options.showLaser" class="laser">激光</span>
            <span v-if="options.showPlan&&navigation" class="path">计划路径</span>
            <span v-if="navigation&&options.showPrediction" class="arc">局部轨迹</span>
            <span v-if="options.showTrail" class="trail">实际轨迹</span>
            <small id="cursor" v-if="!space">{{ui.cursor}}</small>
          </div>
        </Teleport>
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
      <aside v-show="!navigation">
        <SceneCapture v-model:section="captureSection" :visible="capture" :frame="live" :scene-name="ui.scene.name" :preset-survey="ui.scene.presetSurvey!==false" :records="records"
                      :review="playback.replaying" :recorder="recorder" :recordable="recordable" :archive="archive"
                      :blocked="!!(lock||session.failed||session.restarting||session.pending||ui.scene.missing)"
                      :access="access" :send="send" v-model:full="fullRecording" @leave="suspend"/>
        <Teleport defer to="#surveyInset" :disabled="!floating">
        <article class="twin" :hidden="floating&&(!ui.inset||sticks.state.visible)">
          <div class="bar"><b id="twinTitle" v-text="!space?'三维场景':overview?'地形预览':localScan?'激光预览':'二维地图'"></b>
            <small id="twinMode" v-if="space" v-text="overview?'起点 · 0, 0':current.phase==='mapping'?'建图中':current.map?n(current.map.res*100,0)+' cm / 格':localScan?'里程计':'待建图'"></small>
            <button v-if="!space" id="insetCamera" :aria-pressed="ui.lens==='first'"
                    :title="ui.lens==='first'?'切回机器人视图':'查看模拟第一人称视角'"
                    @click="ui.lens=ui.lens==='first'?'follow':'first'">{{ui.lens==='first'?'跟随':'第一人称'}}</button>
            <button id="swapView" :disabled="!ui.world" @click="ui.space=!ui.space" aria-label="交换主副视图" title="交换主副视图"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 8h16l-4-4m4 12H4l4 4"/></svg></button></div>
          <div id="world" ref="inset" style="cursor:pointer" @pointerdown.capture.stop @click.stop="ui.space=!ui.space">
            <span id="modelHint" :hidden="!!ui.world" v-text="ui.modelHint"></span>
            <span v-if="space&&!current.map&&!localScan&&!overview" id="mapHint">{{current.phase==='mapping'?'等待首张地图':'尚无地图'}}</span>
          </div>
          <Teleport defer :to="space?'#view':'#world'">
            <span class="sceneNotice" role="status" v-if="ui.sceneNotice">
              {{ui.sceneNotice}}
              <button v-if="ui.sceneError&&!ui.scene.missing" @click="ui.world.retry()">重试</button>
            </span>
          </Teleport>
          <div class="caption"><span id="coords" v-text="current.pose?xy(current.pose):'—'"></span><span id="heading" v-text="current.pose?'航向 '+deg(current.pose[2])+'°':'—'"></span></div>
        </article>
        </Teleport>
        <article class="task" v-show="!capture||captureSection==='实时建图'||surveying||autoSurvey">
          <div class="bar">
            <b v-if="manual" id="taskTitle">{{!capture&&(surveying||control.saving)?'手动建图':'运动遥控'}}</b>
            <Teleport v-if="manual" defer to="#navSticks" :disabled="!navigation">
            <div class="stickTools">
              <button id="stick-toggle" title="虚拟摇杆" aria-label="虚拟摇杆" :aria-pressed="sticks.state.visible"
                      :disabled="sticks.state.blocked" @click="sticks.toggle">
                <svg aria-hidden="true" viewBox="0 0 24 24"><path d="M4 16h16l2 5H2zM12 16V9m-4-4a4 4 0 1 0 8 0 4 4 0 1 0-8 0"/></svg>
              </button>
              <button v-if="sticks.state.available" id="pad-toggle" :title="gamepadLabel" :aria-label="gamepadLabel"
                      :aria-pressed="sticks.state.selected!==null" :disabled="sticks.state.blocked" @click="sticks.togglePad">
                <svg aria-hidden="true" viewBox="0 0 24 24"><path d="M7 5h10q3 0 4 7l1 5q0 4-4 2l-3-3H9l-3 3q-4 2-4-2l1-5q1-7 4-7zM6 10.5h5M8.5 8v5M15 11h.1M18 9h.1"/></svg>
              </button>
            </div>
            </Teleport>
            <span v-if="!navigation" id="phase" :data-phase="current.phase">{{phaseLabel}}</span>
            <span id="surveyAccess" :hidden="playback.replaying"></span>
          </div>
          <div class="form">
            <Teleport v-if="manual" defer to="#navDevice" :disabled="!navigation">
            <div id="device-controls">
              <div v-if="navigation&&live.goal&&!surveying&&!control.saving" class="takeoverTask">
                <span>{{remaining}}</span>
                <button id="returnTask" :disabled="!returning" @click="access.returnTask">返回任务</button>
              </div>
              <MotionPad :sim="controls"/>
              <button v-if="!capture&&(surveying||control.saving)" class="returnCapture" @click="openCapture">返回采集建图</button>
              <div v-if="!capture&&!surveying&&!control.saving" class="action poseActions">
                <button id="stand" @click="controls.posture(false)" :disabled="!movable||controls.active.value">站立</button>
                <button id="down" @click="controls.posture(true)" :disabled="!movable||controls.active.value">趴下</button>
              </div>
            </div>
            </Teleport>
            <div id="operateNotice"></div>
            <Teleport defer :to="navigation?'#navNotice':capture?'#surveyNotice':'#operateNotice'">
              <p id="message" :hidden="!phaseMessage" :data-error="!!session.notice||['error','blocked'].includes(live.phase)" v-text="phaseMessage" role="status"></p>
            </Teleport>
            <div id="operateRecord"></div>
            <Teleport defer to="#navExtras" :disabled="!navigation">
            <div class="extras">
              <SimulationTabs v-if="!capture&&(!executing||!navigation)" :dashboard="dashboard"/>
              <a v-if="!executing||!navigation" class="sample-link" title="点云示例" aria-label="点云示例" :href="dashboard+'/pointcloud'" @click="suspend">点云示例</a>
              <button v-if="navigation&&!standalone" id="gridPreview" @click="pickResource({url:bench.links.plan,name:'本地栅格预演'})">本地栅格预演</button>
              <button id="replay" :hidden="live.active||playback.replaying" :disabled="lock||live.active||playback.replaying||!!playback.loading||!live.replay_available"
                      @click="playDemo">{{playback.loading?'读取中…':'实录回放'}}</button>
              <button id="clear" :disabled="playback.replaying||lock||inflight||editingLocked" :hidden="!live.crate" @click="act(()=>send('crate',{clear:true}))">移除障碍</button>
            </div>
            </Teleport>
          </div>
        </article>
      </aside>
      <NavigationPanel v-show="navigation" :unavailable="!binding" :binding="binding" :points="places" :patrol="patrol"
                       :teaching="live.scanPlanner?.taught?taught?.name:null" :locked="!!goalLocked" :executing="executing" :manual="manual" :review="playback.replaying" :progress="completed"
                       :total="total" v-model:loops="ui.loops" :route="ui.route"
                       @route="ui.route=$event" @names="names=$event" @apply="applyPlaces" @mode="setPatrol">
        <template #status><div id="navSticks"></div><span v-if="navigation" id="phase" :data-phase="current.phase">{{phaseLabel}}</span></template>
        <template #caption>
          <div id="taskSession">
            <button id="relocalize" v-if="binding&&live.active" :disabled="!canLocate" @click="act(()=>send('relocalize'))"
                    title="停稳后重新匹配当前地图">重新定位</button>
          </div>
          <div id="navNotice"></div>
        </template>
        <template #empty>
          <template v-if="!inflight">
            <b>{{session.failed?'地图状态不可用':'尚未载入地图'}}</b>
            <span v-if="!standalone">从顶部选择已有地图，或前往采集建图。</span>
            <button class="primary" @click="openCapture">前往采集建图</button>
          </template>
        </template>
        <template #review>
          <div class="navReplay">
            <div class="meta"><span>位置</span><span>{{current.pose?xy(current.pose):'—'}}</span></div>
            <div class="meta"><span>航向</span><span>{{current.pose?deg(current.pose[2])+'°':'—'}}</span></div>
            <div id="replayMetrics"></div>
          </div>
        </template>
        <template #editor>
          <div v-if="!binding&&!playback.replaying&&live.phase!=='boot'" class="surveyLine">
            请先选择已保存的地图 <a href="/simulation#capture">前往采集建图</a>
          </div>
          <div v-if="locations&&!playback.replaying&&binding" class="teachDesk locations">
            <div><button :aria-expanded="options.showLocations" @click="options.showLocations=!options.showLocations">{{options.showLocations?'收起候选':'查看两个定位'}}</button>
              <small v-if="searchMargin!=null" title="两个位置的匹配分越接近，越难单靠点云区分">候选分差 {{n(searchMargin)}}</small>
            </div>
            <template v-if="options.showLocations">
              <small>二维图中箭头表示朝向。分数来自最近一次全图搜索。</small>
              <div v-for="(p,i) in locations.poses" :key="i">
                <strong :class="i?'alternate':'primaryPose'">{{i?'B 备选':'A 当前'}}</strong>
                <span>{{n(p[0])}}, {{n(p[1])}} m · {{heading(p[2])}}°</span>
                <span>{{n(100*locations.scores[i])}} 分</span>
              </div>
              <button :disabled="!canLocate" @click="act(()=>send('relocalize',{candidate:locations.id}))">按 B 重新定位</button>
            </template>
          </div>
          <div v-if="!taught&&!playback.replaying&&binding" class="teachDesk"><details><summary>导航设置 · {{planner}}</summary>
            <select v-model="planner" aria-label="巡检规划器"><option>SCAN-Planner</option><option>Nav2</option></select>
          </details></div>
          <div v-if="taught&&!playback.replaying" class="teachDesk">
            <div><strong>{{taught.name}}</strong><small>示教 · {{taught.keys.length}} 个关键点 · {{Math.round(taught.duration)}} 秒</small></div>
            <div v-if="planner==='SCAN-Planner'&&startRange!=null">
              <span>距示教起点 {{n(startRange)}} m</span>
            </div>
            <div v-if="routeEdit"><input v-model="routeEdit" maxlength="50"><button @click="manageRoute('rename_route')">保存</button><button @click="routeEdit=''">取消</button></div>
            <div v-else-if="routeDelete"><span>只删除路线，保留地图？</span><button @click="manageRoute('delete_route')">确认删除</button><button @click="routeDelete=false">取消</button></div>
            <div v-else>
              <select v-model="planner" aria-label="巡检规划器"><option>SCAN-Planner</option><option>Nav2</option></select>
              <button @click="routeEdit=taught.name">重命名</button>
              <button @click="routeDelete=true">删除路线</button>
            </div>
            <div><label>圈数 <input type="number" min="1" max="8" v-model.number="repeatLoops"></label>
              <label><input v-model="backHome" type="checkbox"> 返回起点</label>
            </div>
            <button class="primary" :disabled="goalLocked||live.active&&!live.localized||control.granted" @click="repeatRoute">{{planner==='Nav2'?'载入 Nav2 站点':'开始自主巡检'}}</button>
          </div>
          <label v-if="planner==='Nav2'&&binding&&!live.active&&!playback.replaying" class="teachDesk">
            <input id="cmu" v-model="cmu" type="checkbox">裸机多边形轮廓与实时地形感知
          </label>
          <div v-if="live.active&&live.cmuFrames!=null" class="meta">AS2 多边形 · CMU 已处理 {{live.cmuFrames}} 帧</div>
          <div id="navForm" v-show="binding||playback.replaying">
            <div v-if="patrol" class="patrolEditor">
              <div class="patrolTools">
                <span :id="executing?null:'patrolProgress'" :data-completed="completed" aria-live="polite">站点 · {{stops.length}}</span>
                <button v-if="sceneTargetsNow.example.length" id="patrolExample" :disabled="goalLocked||ui.scene.missing" @click="editStops(sceneTargetsNow.example)" title="用双站示例替换当前列表">双站示例</button>
                <button id="patrolClear" :disabled="goalLocked||!stops.length" @click="editStops([])">清空</button>
              </div>
              <ol id="patrolList" ref="patrolList" aria-label="巡检顺序，坐标单位米">
                <li v-for="(stop,i) in stops" :key="i" :data-waypoint="i" :aria-current="i===activeStop&&i>=roundProgress?'step':null" :class="{visited:i<roundProgress}">
                  <span class="stopNumber">{{i+1}}</span>
                  <span class="stopPosition" :title="xy(stop)">{{names[i]||n(stop[0])+', '+n(stop[1])}}</span>
                  <span class="stopYaw" :data-auto="!!automatic(i)" :title="automatic(i)?'自动选择到站朝向':'手动指定朝向'">{{stop[2]===null?'自动':deg(stop[2])+'°'}}</span>
                  <button class="move-up" :disabled="goalLocked||!i" title="上移" :aria-label="'上移第 '+(i+1)+' 站'" @click="moveStop(i,-1)"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 15 6-6 6 6"/></svg></button>
                  <button class="move-down" :disabled="goalLocked||i===stops.length-1" title="下移" :aria-label="'下移第 '+(i+1)+' 站'" @click="moveStop(i,1)"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></button>
                  <button class="remove-stop" :disabled="goalLocked" title="删除" :aria-label="'删除第 '+(i+1)+' 站'" @click="editStops(ui.stops.filter((_,j)=>j!==i))"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6 6 18"/></svg></button>
                </li>
              </ol>
              <div v-if="!stops.length" class="patrolEmpty" title="默认自动选择朝向，拖动可指定朝向">{{space?'切换至二维地图添加站点':'在地图上选择 2–'+maxStops+' 个站点'}}</div>
            </div>
            <div v-else class="fields"><label>目标点<select id="goal" :disabled="goalLocked||ui.scene.missing" :value="ui.preset" @change="chooseGoal">
              <option v-for="p in sceneTargetsNow.presets" :key="p.value" :value="p.value">{{p.label}}</option>
              <option value="custom">地图选点</option></select></label>
            <label>朝向 °<input id="yaw" placeholder="自动" title="留空自动选择朝向，输入角度指定朝向" :disabled="goalLocked" v-model="ui.yaw" @change="changeYaw" type="number" min="-180" max="180" step="1"></label></div>
            <div class="meta">
              <span v-if="!patrol" id="target">{{xy(playback.replaying&&goal?goal:ui.selected)}}</span>
              <span v-else-if="stops.length===1">再添加至少 1 站</span>
              <span v-else-if="current.phase!=='arrived'&&activeStop>=0">目标站 {{activeStop+1}}</span>
              <span v-else-if="stops.length" title="坐标 X、Y，单位米">按顺序逐站导航</span>
              <span v-if="patrol && current.route_ids?.length" id="routeIds" :title="current.route_ids.join(' → ')">路网引导 · {{current.route_ids.length}} 节点</span>
              <span v-if="length&&current.phase!=='arrived'" id="distance">规划 {{n(length)}} m</span>
            </div>
          </div>
        </template>
        <template #manual>
          <div id="navDevice"></div>
        </template>
        <template #execution>
          <div v-if="live.scanPlanner" class="teachDesk">
            <strong v-if="live.scanPlanner.approachingStart">前往示教起点 · {{n(startRange)}} m</strong>
            <strong v-else>SCAN-Planner · {{live.scanPlanner.index+1}} / {{live.scanPlanner.reference.length}}</strong>
            <span>{{live.scanPlanner.hz?.toFixed(2)??'—'}} Hz · 规划 {{live.scanPlanner.planningMs?.toFixed(2)??'—'}} ms</span>
            <button v-if="running" @click="send('pause')">紧急停止</button>
            <button v-else-if="['paused','blocked'].includes(live.phase)" @click="send('resume')">继续巡检</button>
          </div>
          <span v-if="patrol" id="patrolProgress" :data-completed="completed">
            第 {{live.loop||1}} / {{cycles}} 圈 · {{names[activeStop]||'目标站 '+(activeStop+1)}}
          </span>
          <span v-else>目标 {{xy(live.scanPlanner?live.goal:ui.selected)}}</span>
          <div class="executionStats">
            <span><small>当前速度 · m/s</small><strong>{{n(current.speed)}}</strong></span>
            <span v-if="live.scanPlanner"><small>已行走 · m</small><strong>{{n(live.scanPlanner.distance)}}</strong></span>
            <span v-else><small>路径长度 · m</small><strong>{{current.path?.length?n(length):'—'}}</strong></span>
          </div>
        </template>
        <template #actions>
            <div v-if="control.confirmation" class="resumeTask" role="group" aria-label="确认返回任务">
              <p>从当前位置重新规划并继续{{patrol?'巡检':'导航'}}。{{remaining}}</p>
              <div class="action">
                <button id="confirmResume" :disabled="lock" @click="access.confirm" class="primary">确认并继续</button>
                <button id="stayPaused" @click="control.confirmation=null">保持暂停</button>
              </div>
            </div>
            <div v-else v-show="!!binding" class="action">
              <button id="plan" :hidden="executing&&live.phase!=='paused'" :class="{primary:goLocked&&!planLocked}" :disabled="planLocked" @click="plan()" v-text="session.pending||live.phase==='planning'?'规划中…':patrol&&completed?'从首站预览':'预览路径'"></button>
              <button id="go" :data-pause="running" :disabled="goLocked" @click="go" v-text="goLabel" :class="{primary:!goLocked}"></button>
              <button id="cancel" :hidden="playback.replaying||!session.pending&&(!live.active||!live.goal||live.phase==='arrived')" :disabled="lock||!!control.waiting" @click="cancel" title="取消任务">取消</button>
            </div>
          <div v-if="live.stopSource && live.phase==='running' && live.goal && live.pose" class="meta">
            碰撞监控停车 · {{live.stopSource}} · 当前位置 {{xy(live.pose)}} · 距目标
            {{(100*Math.hypot(live.pose[0]-live.goal[0],live.pose[1]-live.goal[1])).toFixed(1)}} cm · 未到站
          </div>
          <div v-if="live.approachSource && live.phase==='running'" class="meta">碰撞监控 · 预测减速</div>
          <div v-if="live.networkActive && live.phase==='running' && live.routeEdge" class="meta">
            当前路段 {{live.routeEdge}}{{live.rerouted?' · 已重新选路':''}}
          </div>
          <NearbyStops :stops="result.record?.nearby||live.nearby"/>
          <div class="taskResult" v-if="result.record" role="status">
            <span v-if="result.record.error">{{result.record.error}}</span>
            <template v-else>
              <span>
                {{result.record.status==='completed'?'已完成 · 含就近停靠':result.record.status==='arrived'?'已完成':result.record.status==='cancelled'?'已取消':'任务中止'}}
                · {{result.record.completed}} / {{result.record.total}} 站
                <template v-if="Number.isFinite(result.record.travel)"> · 实际 {{n(result.record.travel)}} m</template>
              </span>
              <a :href="records+'patrol/results/'+result.record.id">查看轨迹</a>
            </template>
          </div>
          <div id="taskArchive"></div>
          <div id="navExtras"></div>
        </template>
        <template #advanced>
          <div v-if="navigation" class="advancedLayers">
            <label><input type="checkbox" id="showPrediction" v-model="options.showPrediction">局部预测轨迹</label>
            <label><input type="checkbox" id="showCandidates" v-model="options.showCandidates">候选轨迹（下次预览生效）</label>
            <label><input type="checkbox" id="showStop" :disabled="!current.stopZone" v-model="options.showStop">碰撞停止区</label>
            <label><input type="checkbox" id="showGlobal" v-model="options.showGlobal">全局代价地图</label>
            <label><input type="checkbox" id="showLocal" v-model="options.showLocal">局部代价地图</label>
          </div>
          <div id="navMetrics"></div>
          <NavigationDiagnostics v-if="navigation" :frame="current"/>
        </template>
      </NavigationPanel>
    </div>
    <div class="simStrip">
    <div id="navLegend"></div>
    <div v-if="capture" id="survey" aria-label="仿真感知预览">
      <span v-for="[label,value] in survey" :key="label">{{label}} <b>{{value}}</b></span>
    </div>
    <Teleport defer :to="navigation?(playback.replaying?'#replayMetrics':'#navMetrics'):'#surveyMetrics'" :disabled="!floating">
    <section id="metrics" aria-label="运行指标" :hidden="!metricsVisible">
      <div v-for="[id,label,value] in metrics" :key="id"><small v-text="label"></small><strong :id="id" v-text="metricsVisible?value:'—'"></strong></div>
    </section>
    </Teleport>
    <small id="resolution" :hidden="capture||!current.map&&!overview" title="栅格分辨率" v-text="overview?'地形 · '+n(ui.scene.terrain.res*100,0)+' cm / 格':current.map?'SLAM · '+n(current.map.res*100,0)+' cm / 格':''"></small>
    <button id="showFeedback" ref="feedbackButton" :aria-expanded="ui.feedback" @click="ui.feedback=!ui.feedback" aria-controls="feedback"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M2 12h5l3-8 4 16 3-8h5"/></svg>关节反馈</button>
    </div>
    <article class="feedback" id="feedback" :hidden="!ui.feedback">
      <div class="bar"><b>关节角度 · 运动学估算</b><button id="closeFeedback" @click="closeFeedback" aria-label="关闭关节反馈"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M6 18 18 6"/></svg></button></div>
      <div id="surveyMetrics"></div>
      <div id="angles"><span v-for="(angles,leg) in feedback.legs" :key="leg"><strong v-text="leg"></strong>{{angles}}</span></div>
      <div v-if="current.body && current.velocity">
        <small id="bodyVelocity">机身速度　前向 {{n(current.velocity[0])}}　横向 {{n(current.velocity[1])}} m/s</small>
        <small> · 角速度 {{n(current.velocity[2])}} rad/s</small>
        <div><small>AS2 EDU 站立外形　{{[current.body.length,current.body.width,current.body.height].map(v=>Math.round(v*1000)).join(' × ')}} mm　约 {{current.body.mass}} kg</small></div>
      </div>
      <small id="sensor" v-text="feedback.sensor"></small>
      <footer><span id="stack">MuJoCo · ROS 2 Lyrical · {{current.localization?current.localization+' · ':''}}{{current.scanPlanner?'SCAN-Planner':planner}}</span><span v-if="patrol&&navigation&&planner==='Nav2'">{{current.networkActive?'Route Server · ':''}}NavigateToPose</span><span>AS2 · {{current.simBase||'仿真'}}</span></footer>
    </article>
  </div>
</template>

<style scoped>
.simDesk[data-task="capture"] :deep(.motionModes){display:none}
</style>

<style scoped>
.teachDesk{display:grid;gap:8px;padding:12px 0;border-bottom:1px solid #8998ad42;font-size:13px}
.teachDesk>div{display:flex;align-items:center;justify-content:space-between;gap:6px;flex-wrap:wrap}
.teachDesk small{opacity:.78}
.locations{font-variant-numeric:tabular-nums}
.locations .primaryPose{color:#1964bd}
.locations .alternate{color:#8642b1}
.teachDesk input[type=number]{width:52px}
.teachDesk button,.teachDesk select{min-height:30px}
</style>
