<script setup>
import {computed, effectScope, inject, nextTick, reactive, shallowReactive, shallowRef, watch, useTemplateRef, onMounted, onBeforeUnmount} from 'vue'
import {useEventListener} from '@vueuse/core'
import {body, angle, headings, create} from './planner.js'
import {actions, draftKey, empty, gridPlace, gridTarget, readDraft, manualStep, maxGoals, patrolTracker, planPatrol} from './patrol.js'
import {saveResult} from './patrolStore.js'
import {gridRun} from './missionHistory.js'
import {useWalkCanvas} from './useWalkCanvas.js'
import {useTeleop} from '../control/useTeleop'
import {useVideo} from '../communication/useVideo'
import {useDevice} from '../communication/device'
import DeviceLink from '../communication/DeviceLink.vue'
import CaptureMotion from '../data/CaptureMotion.vue'
import MotionPad from '../control/MotionPad.vue'
import MapViewTools from '../mapping/MapViewTools.vue'
import NavigationPanel from './NavigationPanel.vue'
import SimulationRecorder from '../simulation/SimulationRecorder.vue'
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
const draft=reactive({start:empty(),goals:[empty()],patrol:false,loops:1})
const goals=computed(()=>draft.patrol?draft.goals:draft.goals.slice(0,1))
const places=computed(()=>goals.value.map(goal=>gridPlace(map,goal)))
const markers=computed(()=>[draft.start,...goals.value])
const cycles=computed(()=>draft.patrol?draft.loops:1)
const total=computed(()=>goals.value.length*cycles.value)
const routeAsset=shallowRef(null)
const host=useTemplateRef('host')
const surface=useTemplateRef('surface')
const root=shallowRef(null)
onMounted(()=>{
  const sheet=new CSSStyleSheet()
  sheet.replaceSync(css+'\n'+navigationPanelCss+'\n'+motionCss)
  root.value=host.value.attachShadow({mode:'open'})
  root.value.adoptedStyleSheets=[sheet]
})
watch(surface,element=>{if(element)restore()},{flush:'post'})
useEventListener(document,'visibilitychange',()=>{if(document.hidden)pause()})
useEventListener(window,'blur',()=>pause())
useEventListener(window,'pagehide',()=>{pause();finishReport('interrupted')})
onBeforeUnmount(()=>{pause();finishReport('interrupted');release()})

const {resolution:r,pixels,replay}=map
const scale=r*100+' cm / 格'
const example=map.version==='94b751297c79c6004d5a79c9e0dd1e6f95382db7851933f02f64084edac89abb'
const comparison=replay?'紫色候选 · 灰色轨迹 · 相差 '+(100*Math.hypot(...replay.xy.map((v,k)=>v-replay.prior[k]))).toFixed(1)+' cm':''
let planner,controller,frame,previous,elapsed=0,frameId=0,manualAt=0
const ui=shallowReactive({route:{path:[]},pad:3,camera:true,playing:false,state:null,previewStep:0,
  failure:'',active:0,saved:'',offset:0,report:'',manual:null,returning:false})
const camera=workspace?useVideo(computed(()=>hasVideo.value&&ui.camera)):null
const count=computed(()=>ui.route.path.length)
const incomplete=computed(()=>draft.start.i<0||goals.value.some(g=>g.i<0)||draft.patrol&&goals.value.length<2)
const executing=computed(()=>!!ui.state&&!ui.state.done||ui.returning&&!ui.state)
const manual=computed(()=>!!ui.manual||liveManual.value)
const locked=computed(()=>executing.value||manual.value)
const switchPrompt=useTemplateRef('switchPrompt')
async function checkGridSwitch(kind,name){
  if(!locked.value&&!recorder.value?.active)return true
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
const step=computed(()=>ui.state?.index??ui.previewStep)
const pose=computed(()=>ui.manual||ui.state||ui.route.path[step.value])
const poseLabel=computed(()=>{
  const point=pose.value
  return point?point.xy.map(v=>v.toFixed(2)).join(', ')+' m · '+(point.yaw*180/Math.PI).toFixed(1)+'°':'—'
})
const canvas=useWalkCanvas(surface,map,()=>({
    planner,path:ui.route.path,pose:pose.value,state:ui.manual?null:ui.state,
    markers:markers.value,patrol:draft.patrol,progress:progress.value,trail:run?.track||[],
    liveManual:liveManual.value,locked:locked.value
  }),place)
const {display,draw}=canvas
const recordable=computed(()=>!!count.value&&!manual.value&&!ui.state?.done&&(step.value===0||!!ui.state))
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
  if(planner){canvas.cancelDrag();finishReport('interrupted');plan()}
})
watch(liveManual,active=>{
  if(active)display.follow=false
  draw()
})

let run=null,lastSample=-1
function finishReport(status){
  const result=run?.finish(status,progress.value,elapsed)
  if(result)saveResult(result).catch(e=>{ui.report='未能保存任务结果 · '+e.message})
}
function pause(){
  if(ui.playing)recordPose('paused',true)
  ui.playing=false
  cancelAnimationFrame(frame)
}
function recordPose(phase,force=false){
  const point=pose.value
  if(!point){sample.value={};return}
  if(!force&&elapsed-lastSample<.1)return
  lastSample=elapsed
  run?.observe(point.xy,elapsed,phase,recorder.value?.active?recorder.value.summary?.id:undefined)
  if(!canArchive.value)return
  const xyh=[...point.xy,point.yaw]
  sample.value={active:true,run:map.version,frame:++frameId,t:elapsed,phase,truth:xyh,pose:xyh,
    mapFrame:'map',mapId:map.version,sourceMapId:mapId,completed:progress.value,stations:total.value}
}
function seek(index){
  pause()
  if(!ui.returning||index!==0){
    recorder.value?.stop()
    elapsed=0
  }
  release()
  controller=ui.state=null
  ui.failure=''
  ui.previewStep=index
  draw()
  recordPose('preview',true)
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
      canvas.snapshot(before+1)
    }
    remaining-=dt
  }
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
  if(!ui.state&&step.value)seek(0)
  if(!ui.state||ui.state.done){
    if(!ui.returning){canvas.clearImages();elapsed=0}
    try{controller=patrolTracker(planner,ui.route)}
    catch(err){seek(0);ui.failure=err.message;return}
    ui.state=controller.snapshot()
  }
  if(!run?.active){
    ui.report=''
    run=gridRun({binding:binding.value,route:routeAsset.value,environment:simulated.value?'sim':'real',
      total:total.value,path:ui.route.path})
    recordPose('running',true)
  }
  ui.playing=true;previous=performance.now()
  frame=requestAnimationFrame(animate)
}
useEventListener(window,'keydown',event=>{
  if(event.code==='Escape')display.layers=false
  if(manual.value||!ui.playing||event.isComposing||document.querySelector('dialog[open]'))return
  if(event.code==='Space'||event.code==='Escape'){event.preventDefault();pause()}
},{capture:true})

function rebuild(){
  planner=create(map,ui.pad/100)
  plan()
}
function loadDraft({start,goals,patrol,loops,pad}){
  Object.assign(draft,{start,goals,patrol,loops:loops||1})
  ui.active=start.i<0?0:1
  if(ui.pad===pad)rebuild()
  else ui.pad=pad
}
function reset(){
  loadDraft({start:empty(example?7044:-1),goals:[empty(example?9847:-1)],patrol:false,pad:3})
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
  if(saved)loadDraft(saved)
  else reset()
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
  if(locked.value)return
  draft.patrol=patrol
  if(patrol&&draft.goals.length===1&&draft.goals[0].i>=0)draft.goals.push(empty())
  ui.active=markers.value.findIndex(v=>v.i<0)
  if(ui.active<0)ui.active=1
  plan()
}
function applyPlaces({patrol,points,loops,index}){
  if(locked.value)return
  try{
    const targets=points.map(point=>gridTarget(map,point))
    Object.assign(draft,{goals:targets,patrol,loops:loops||1})
    ui.active=draft.start.i<0?0:Math.max(0,Math.min(index||0,targets.length-1))+1
    plan()
  }catch(e){
    draft.goals=[empty()]
    ui.active=draft.start.i<0?0:1
    plan()
    ui.route={path:[],error:e.message}
  }
}
function setLoops(loops){
  if(locked.value)return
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
function plan(resume){
  const start=resume?{...resume,manual:true}:draft.start
  ui.returning=!!resume
  ui.offset=resume?progress.value:0
  ui.saved=''
  if(!resume){
    canvas.clearImages()
    run=null
    persist()
  }
  ui.route=planPatrol(planner,pixels,{start,goals:goals.value,patrol:draft.patrol,loops:cycles.value,offset:ui.offset})
  seek(0)
}
function realTakeover(){
  pause()
  canvas.cancelDrag()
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
  plan(ui.manual)
}
function takeover(){
  if(!simulated.value||ui.manual||!count.value||ui.state?.done||ui.state?.wait)return
  pause()
  canvas.cancelDrag()
  ui.manual=ui.route.path[ui.state?.index||0]
  manualAt=performance.now()
  recordPose('manual',true)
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
      const next=manualStep(planner,ui.manual,command)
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
function place(i,a){
  Object.assign(markers.value[ui.active],{i,a})
  if(planner.poses(i,a).length){
    if(!ui.active)ui.active=1
    else if(draft.patrol&&markers.value[ui.active+1]?.i===-1)ui.active++
  }
  plan()
}
function save(){
  const {path,length,stops}=ui.route
  if(!path.length)return
  const data={offline_only:true,map_sha256:map.version,frame:draftMap.frame,resolution:r,origin:map.origin,
    body_m:body,margin_m:planner.pad,loops:cycles.value,length_m:length,stations:stops,
    poses:path.map(({xy,yaw})=>({xy_m:xy,yaw_rad:yaw}))}
  const a=document.createElement('a')
  a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}))
  a.download='as2-offline-'+map.version.slice(0,8)+'.json'
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),1000)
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
            <canvas ref="surface" @pointerdown="canvas.startDrag" @pointermove="canvas.moveDrag" @contextmenu.prevent
              @pointercancel="canvas.cancelDrag" @pointerup="canvas.finishDrag" @wheel.prevent="canvas.magnify(Math.exp(-$event.deltaY*.0015),$event)"
              :class="{panning:display.pan||locked}" title="点击选点，拖动设置朝向，右键平移，滚轮缩放" id="map" aria-label="导航栅格地图"></canvas>
            <MapViewTools class="gridTools" v-model:space="display.space" :follow="display.follow" :disable-follow="!count||liveManual"
                          :layers="display.layers" @toggle-follow="canvas.focusRobot" @toggle-layers="display.layers=!display.layers">
              <template #pan><button :aria-pressed="display.pan" @click="display.pan=!display.pan" title="也可按住右键拖动">平移</button></template>
              <button v-if="hasVideo" :aria-pressed="ui.camera" @click="ui.camera=!ui.camera">相机</button>
            </MapViewTools>
            <div class="mapLayerMenu" v-show="display.layers" @keydown.esc="display.layers=false">
              <label><input type="checkbox" v-model="display.showPlan">计划路径</label>
              <label><input type="checkbox" v-model="display.showTrack">预演轨迹</label>
              <label><input type="checkbox" id="shape" v-model="display.shape">机体轮廓</label>
              <label><input type="checkbox" id="inflate" v-model="display.inflate">膨胀区域</label>
              <label v-if="comparison"><input type="checkbox" id="compare" v-model="display.compare">定位对比</label>
            </div>
            <div v-if="!display.layers&&(display.space||display.compare)" id="replay">
              <span v-if="display.space">3D 栅格 · 障碍高度为示意值</span>
              <span v-if="display.compare">{{ comparison }}</span>
            </div>
            <div class="mapZoom" role="group" aria-label="地图缩放">
              <button aria-label="放大地图" @click="canvas.magnify(1.35)">＋</button>
              <button aria-label="缩小地图" @click="canvas.magnify(1/1.35)">−</button>
              <button aria-label="查看全图" id="zoom" @click="canvas.fit">⌖</button>
            </div>
            <div class="ruler">{{ display.ruler }}<i :style="{width:display.rulerWidth+'px'}"></i></div>
            <div v-if="hasVideo&&ui.camera" class="mapCamera">
              <video ref="video" autoplay muted playsinline aria-label="真机前置相机" v-show="camera.visible.value"></video>
              <span>前置相机 · {{ camera.status.value }}</span><button @click="camera.toggle">{{ camera.label.value }}</button>
            </div>
            <div id="mapHint" v-if="locked||display.pan">{{ liveManual?'真机遥控 · 未接入实时定位':ui.manual?'栅格接管 · 仅在已验证区域移动':ui.playing?'正在'+(simulated?'预演':'预览')+' · 空格暂停':
              executing?'已暂停 · 等待确认':'平移模式' }}</div>
          </div>
          <div class="legend" :class="{plain:!display.inflate}">
            <span>障碍物</span><span>未知</span><span>膨胀区</span><span>可通行</span>
            <span v-if="display.showPlan">计划路径</span><span v-if="display.showTrack" class="trail">预演轨迹</span>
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
            <output id="pose">{{poseLabel}}</output>
          </template>
          <template #actions>
            <div id="result" role="status" :class="{error:!count&&!incomplete}">
              {{ count?'路径长度':ui.route.error }}<strong v-if="count">{{ ui.route.length.toFixed(2) }} m</strong>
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
            <a v-for="image in display.images" :key="image.url" :href="image.url" :download="'station-'+image.station+'.png'">下载第 {{ image.station }} 站地图快照</a>
          </template>
          <template #advanced>
            <label for="pad">单侧余量 <output id="margin">{{ ui.pad }} cm</output></label>
            <input id="pad" type="range" min="0" max="15" :disabled="executing" v-model.number="ui.pad" aria-label="单侧余量厘米">
            <label for="step">路径检查 <output>{{ poseLabel }}</output></label>
            <input id="step" type="range" min="0" :value="step" :max="Math.max(0,count-1)" :disabled="executing||count<2" @input="seek(+$event.target.value)" aria-label="路径检查">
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
