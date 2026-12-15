<script setup>
import {computed, effectScope, inject, nextTick, reactive, shallowReactive, shallowRef, watch, useTemplateRef, onMounted, onBeforeUnmount} from 'vue'
import {useEventListener, useResizeObserver} from '@vueuse/core'
import {body, angle, headings, create} from '../services/planner.js'
import {actions, draftKey, readDraft, manualStep, maxGoals, patrolTracker, planPatrol} from '../services/patrol.js'
import {useTeleop} from '../composables/useTeleop'
import CaptureMotion from '../sensors/CaptureMotion.vue'
import MotionPad from '../components/MotionPad.vue'
import SimulationRecorder from '../components/SimulationRecorder.vue'
import css from '../styles/planner.css?inline'
import motionCss from '../styles/motion.css?inline'

const {map}=defineProps({map:{type:Object,required:true}})
const bench=inject('bench',null)
const simulated=computed(()=>bench?.env==='sim')
const config=inject('config',null)
const profiles=config?.speeds
const liveManual=shallowRef(false)
const canArchive=computed(()=>simulated.value && bench && config?.entry!=='sensors' && /^[a-f0-9]{64}$/.test(map.version))
const recorder=useTemplateRef('recorder'), sample=shallowRef({})
let elapsed=0,frameId=0,manualAt=0
const key=draftKey(map)
const empty=(i=-1)=>({i,a:null,action:'arrive'})
const draft=reactive({start:empty(),goals:[empty()],patrol:false})
const goals=computed(()=>draft.patrol?draft.goals:draft.goals.slice(0,1))
const markers=computed(()=>[draft.start,...goals.value])
const host=useTemplateRef('host')
const surface=useTemplateRef('surface')
const root=shallowRef(null)
let canvas,ctx
onMounted(()=>{
  const sheet=new CSSStyleSheet()
  sheet.replaceSync(css+'\n'+motionCss)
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
useEventListener(document,'visibilitychange',visibility)
onBeforeUnmount(()=>{pause();release();clearImages()})

const {width:w,height:h,resolution:r,pixels,replay}=map
const scale=r*100+' cm / 格'
const example=map.version==="94b751297c79c6004d5a79c9e0dd1e6f95382db7851933f02f64084edac89abb";
const comparison=replay?"紫色候选 · 灰色轨迹 · 相差 "+(100*Math.hypot(...replay.xy.map((v,k)=>v-replay.prior[k]))).toFixed(1)+" cm":"";
let p,drag,view,controller,frame,previous;
const ui=shallowReactive({route:{path:[]},pad:3,compare:false,inflate:true,shape:true,full:!example,
  playing:false,state:null,step:0,error:"",failure:"",active:0,saved:'',offset:0,
  speed:'fine',manual:null,returning:false,images:[]});
const count=computed(()=>ui.route.path.length);
const button=computed(()=>ui.playing?'暂停':ui.state?.done?'重新播放':ui.state?'继续播放':
  ui.returning?'确认继续':simulated.value?'开始预演':'播放路径')
const progress=computed(()=>ui.offset+(ui.state?.completed||0))
const recordable=computed(()=>!!count.value && !ui.manual && !ui.state?.done && (ui.step===0 || !!ui.state))
const motion=computed(()=>{
  if(ui.manual)return '手动接管'
  if(!ui.state)return ui.failure||(count.value>1?"待命":"—");
  if(ui.state.wait)return '停留 '+Math.ceil(ui.state.wait)+' 秒'
  const label=ui.state.done?"已完成":ui.playing?"播放中":"暂停";
  return label+" · "+ui.state.distance.toFixed(2)+" m";
});
watch(()=>ui.pad,rebuild)
watch(simulated,()=>{liveManual.value=false;if(p){drag=null;plan()}})
watch(()=>ui.inflate,()=>{paintGrid();draw()})
watch(()=>[ui.shape,ui.full,ui.compare],draw)

// Cache one pixel per source cell, then scale the grid without interpolation.
const grid=document.createElement("canvas");
grid.width=w;grid.height=h;
function paintGrid(){
  const bg=grid.getContext("2d"),inflate=ui.inflate;
  for(let i=0;i<pixels.length;i++){
    bg.fillStyle=pixels[i]===0?"#324963":pixels[i]===127?"#cdd9e6":
      !inflate?"#fff":p.count[i]?"#a0e2d7":"#f6d6a0";
    bg.fillRect(i%w,h-1-Math.floor(i/w),1,1);
  }
}
function pause(){
  ui.playing=false;
  cancelAnimationFrame(frame);
}
// Only archive the simulated map-frame pose. There is no sensor feed or
// physics state for a planar rehearsal. Paused time does not advance its clock.
function recordPose(phase,force=false){
  if(!canArchive.value)return
  const pose=ui.manual||ui.state||ui.route.path[ui.step]
  if(!pose){sample.value={};return}
  if(!force && elapsed-sample.value.t<.1)return
  const xyh=[...pose.xy,pose.yaw]
  sample.value={active:true,run:map.version,frame:++frameId,t:elapsed,phase,truth:xyh,pose:xyh,
    mapFrame:'map',mapId:map.version,completed:progress.value,stations:goals.value.length}
}
function seek(step){
  pause();
  if(!ui.returning || step!==0){
    recorder.value?.stop()
    elapsed=0
  }
  release()
  controller=ui.state=null;
  ui.failure="";
  ui.step=step;
  draw();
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
  if(!ui.playing)return;
  let remaining=Math.min((now-previous)/1000,.1);
  previous=now;
  while(remaining>0&&!ui.state.done){
    const dt=Math.min(remaining,.02);
    const before=progress.value
    ui.state=controller.tick(dt);
    elapsed+=dt
    recordPose(ui.state.done?'arrived':ui.state.wait?'dwell':'running',before!==progress.value||ui.state.done)
    if(progress.value!==before && goals.value[before].action==='snapshot'){
      ui.step=ui.state.index
      draw()
      snapshot(before+1)
    }
    remaining-=dt;
  }
  ui.step=ui.state.index;
  if(ui.state.done){
    pause()
    nextTick(()=>recorder.value?.stop())
  }
  else frame=requestAnimationFrame(animate);
  draw();
}
function play(){
  if(ui.playing){recordPose('paused',true);return pause()}
  if(ui.manual)return
  if(ui.state?.done&&ui.returning)plan()
  if(!ui.state&&ui.step){seek(0)}
  if(!ui.state||ui.state.done){
    if(!ui.returning){imageGeneration++;clearImages()}
    try{controller=patrolTracker(p,ui.route);}
    catch(err){seek(0);ui.failure=err.message;return;}
    ui.state=controller.snapshot();
  }
  ui.playing=true;previous=performance.now();
  frame=requestAnimationFrame(animate);
}
function visibility(){if(document.hidden)pause()}
useEventListener(window,'keydown',event=>{
  if(ui.manual||!ui.playing||event.isComposing||document.querySelector('dialog[open]'))return
  if(event.code==='Space'||event.code==='Escape'){event.preventDefault();pause()}
},{capture:true})
function rebuild(){
  p=create(map,ui.pad/100);
  paintGrid();
  plan();
}
function reset(){
  draft.start=empty(example?7044:-1)
  draft.goals=[empty(example?9847:-1)]
  draft.patrol=false
  ui.active=example?1:0
  ui.full=!example;
  if(ui.pad===3)rebuild();
  else ui.pad=3;
}
function restore(){
  let raw=bench?.drafts?.get(key)
  try{if(!raw&&key)raw=localStorage.getItem(key)}catch{}
  const saved=readDraft(raw,map)
  if(!saved)return reset()
  Object.assign(draft,{start:saved.start,goals:saved.goals,patrol:saved.patrol})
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
  draft.patrol=patrol
  if(patrol&&draft.goals.length===1&&draft.goals[0].i>=0)draft.goals.push(empty())
  ui.active=markers.value.findIndex(v=>v.i<0)
  if(ui.active<0)ui.active=1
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
function locationOf({i,a}){
  if(i<0||!p)return '点击地图选择'
  return p.world(i).map(v=>v.toFixed(2)).join(', ')+' m · '+(a===null?'自动':a*360/headings+'°')
}
function plan(start=draft.start,offset=0){
  ui.returning=start!==draft.start
  ui.offset=offset
  ui.saved=''
  if(!ui.returning){imageGeneration++;clearImages();persist()}
  const remaining=goals.value.slice(offset)
  let error="";
  for(const [k,{i,a}] of [start,...remaining].entries()){
    const name=!k?'起点':draft.patrol?'第 '+(k+offset)+' 站':'终点'
    if(i<0) error="请选择"+name;
    else if(pixels[i]!==254) error=name+(pixels[i]===127?"在未知区":"在障碍物上");
    else if(!p.count[i]) error=name+"在膨胀区";
    else if(a!==null&&!p.fits(i,a)) error=name+"朝向受阻，请单击自动选朝向";
    if(error)break
  }
  if(!error&&draft.patrol&&goals.value.length<2)error='巡检至少需要两站'
  ui.route=error?{path:[]}:planPatrol(p,start,remaining);
  ui.error=error||ui.route.error;
  seek(0);
}

const controls=shallowRef(null)
let scope,keys
function release(){
  keys?.abort()
  scope?.stop()
  scope=keys=null
  ui.speed='fine'
  controls.value=ui.manual=null
}
function rejoin(){
  if(!ui.manual)return
  elapsed+=(performance.now()-manualAt)/1000
  plan(ui.manual,progress.value)
}
function takeover(){
  if(!simulated.value||ui.manual||!count.value||ui.state?.done)return
  pause()
  ui.manual=ui.route.path[ui.state?.index||0]
  manualAt=performance.now()
  recordPose('manual',true)
  ui.step=ui.state?.index||0
  ui.failure=''
  draw()
  keys=new AbortController()
  scope=effectScope()
  let last=0
  controls.value=scope.run(()=>useTeleop({ui,speeds:profiles,available:()=>!!ui.manual&&simulated.value,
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
function draw(){
  const {route,full}=ui;
  const state=ui.manual?null:ui.state
  const W=canvas.clientWidth,H=canvas.clientHeight,d=devicePixelRatio;
  if(!W||!H)return;
  if(canvas.width!==Math.round(W*d)||canvas.height!==Math.round(H*d)){
    canvas.width=Math.round(W*d);canvas.height=Math.round(H*d);
  }
  ctx.setTransform(d,0,0,d,0,0);
  ctx.setLineDash([]);
  const cx=full?w/2:50,cy=full?h/2:85;
  const s=full?Math.min((W-16)/w,(H-16)/h):Math.min(W/50,H/58);
  const ox=W/2-cx*s,oy=H/2+cy*s;
  view={ox,oy,s};
  ctx.fillStyle="#e7edf5";ctx.fillRect(0,0,W,H);
  const screen=i=>[(i%w+.5)*s+ox,oy-(Math.floor(i/w)+.5)*s];
  ctx.imageSmoothingEnabled=false;
  ctx.drawImage(grid,ox,oy-h*s,w*s,h*s);
  const path=route.path, j=ui.step, pose=ui.manual||path[j];
  ui.pose=pose?(j+1)+" / "+path.length+" · "+pose.a*360/headings+"°":"—";
  if(pose){
    ctx.beginPath();
    for(const v of path) ctx.lineTo(...screen(v.i));
    ctx.lineJoin="round";
    for(const [color,width] of [["white",7],["#245ace",4]]){
      ctx.strokeStyle=color;ctx.lineWidth=width;ctx.stroke();
    }
  }
  const project=xy=>[ox+(xy[0]-map.origin[0])*s/r,oy-(xy[1]-map.origin[1])*s/r];
  if(replay&&ui.compare){
    for(const [pt,color] of [[replay.prior,"#515669"],[replay.xy,"#882cbd"]]){
      const [x,y]=project(pt);
      ctx.beginPath();ctx.arc(x,y,5,0,Math.PI*2);
      ctx.fillStyle=color;ctx.fill();ctx.strokeStyle="white";ctx.lineWidth=1.5;ctx.stroke();
    }
    ctx.beginPath();ctx.moveTo(...project(replay.xy));
    const [x,y]=project(replay.xy);
    ctx.lineTo(x+17*Math.cos(replay.yaw),y-17*Math.sin(replay.yaw));
    ctx.strokeStyle="#882cbd";ctx.lineWidth=2;ctx.stroke();
  }
  if(state){
    ctx.beginPath();
    for(let k=0;k<=state.index;k++)ctx.lineTo(...screen(path[k].i));
    ctx.lineTo(...project(state.xy));ctx.strokeStyle="#007769";ctx.lineWidth=4;ctx.stroke();
    ui.pose=state.xy.map(v=>v.toFixed(2)).join(", ")+" · "+(state.yaw*180/Math.PI).toFixed(1)+"°";
  }
  function outline(i,a){
    ctx.save();ctx.translate(...(i===null?project(state.xy):screen(i)));ctx.rotate(-a*angle);
    const unit=s/r;
    ctx.strokeStyle="#09294b99";ctx.lineWidth=1.2;
    for(const m of [0,p.pad]){
      if(m)ctx.setLineDash([4,3]);
      ctx.strokeRect(-(body.rear+m)*unit,-(body.halfWidth+m)*unit,
        (body.rear+body.front+2*m)*unit,2*(body.halfWidth+m)*unit);
    }
    if(drag){
      ctx.setLineDash([]);ctx.beginPath();ctx.moveTo(.12*unit,0);ctx.lineTo(.3*unit,0);
      ctx.lineTo(.23*unit,-.05*unit);ctx.moveTo(.3*unit,0);ctx.lineTo(.23*unit,.05*unit);ctx.stroke();
    }
    ctx.restore();
  }
  if(ui.shape&&pose&&!drag) outline(state?null:pose.i,state?state.yaw/angle:pose.a);
  if(drag&&drag.a!==null) outline(drag.i,drag.a);
  for(const [k,point] of markers.value.entries()){
    if(point.i<0)continue;
    const color=k<=progress.value?'#06836e':'#cd541e'
    const label=!k?'起':draft.patrol?String(k):'终'
    const [x,y]=screen(point.i);
    ctx.beginPath();ctx.arc(x,y,11,0,Math.PI*2);ctx.fillStyle=color;ctx.fill();
    ctx.strokeStyle="white";ctx.lineWidth=2;ctx.stroke();
    ctx.fillStyle="white";ctx.textAlign="center";ctx.font="bold 12px sans-serif";ctx.fillText(label,x,y+4);
  }
  if(pose&&!drag){
    const unit=s/r;
    ctx.save();ctx.translate(...project(state?.xy||pose.xy));ctx.rotate(-(state?.yaw??pose.yaw));
    drawAS2(ctx,unit,state,path);
    ctx.restore();
  }
  ctx.fillStyle="#162b43dd";ctx.fillRect(10,H-45,Math.max(76,.25*s/r+22),35);
  ctx.fillStyle="white";ctx.fillRect(20,H-19,.25*s/r,2);ctx.font="12px sans-serif";ctx.textAlign="left";ctx.fillText("25 cm",20,H-25);
}
function startDrag(e){
  if(!view||ui.manual||liveManual.value||!e.isPrimary||e.button!==0)return;
  const {ox,oy,s}=view, i=p.cell(Math.floor((e.offsetX-ox)/s),Math.floor((oy-e.offsetY)/s));
  if(i<0)return;
  pause();
  canvas.setPointerCapture(e.pointerId);
  drag={i,a:null,x:e.clientX,y:e.clientY,id:e.pointerId};
};
function moveDrag(e){
  if(drag?.id!==e.pointerId)return;
  const x=e.clientX-drag.x,y=drag.y-e.clientY;
  drag.a=Math.hypot(x,y)<8?null:(Math.round(Math.atan2(y,x)/angle)+headings)%headings;
  draw();
};
function cancelDrag(){drag=null;draw();};
function finishDrag(e){
  if(drag?.id!==e.pointerId)return;
  moveDrag(e);
  const {i,a}=drag;
  drag=null;
  Object.assign(markers.value[ui.active],{i,a})
  if(p.poses(i,a).length){
    if(!ui.active)ui.active=1
    else if(draft.patrol&&markers.value[ui.active+1]?.i===-1)ui.active++
  }
  plan();
};
function save(){
  const route=ui.route;
  if(!route.path.length)return;
  const data={offline_only:true,map_sha256:map.version,frame:"map",resolution:r,origin:map.origin,
    body_m:body,margin_m:p.pad,length_m:route.length,stations:route.stops,poses:route.path.map(({xy,yaw})=>({xy_m:xy,yaw_rad:yaw}))};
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
  if(state&&!state.done){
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
  <div ref="host">
    <Teleport v-if="canArchive" defer to="#pageActions">
      <SimulationRecorder ref="recorder" mode="grid" :frame="sample" :available="recordable"/>
    </Teleport>
    <Teleport v-if="root" :to="root">
      <main id="routePlanner">
        <article class="mapCard">
          <div class="bar">
            <h2>栅格地图</h2><small id="scale">{{ scale }} · {{ map.version?.slice(0,8) }}</small>
            <button id="compare" :hidden="!comparison" :aria-pressed="ui.compare" @click="ui.compare=!ui.compare">定位对比</button>
            <button id="zoom" :disabled="!example" @click="ui.full=!ui.full" v-text="ui.full?'放大路径':'查看全图'"></button>
          </div>
          <div class="mapArea">
            <canvas ref="surface" @pointerdown="startDrag" @pointermove="moveDrag"
              @pointercancel="cancelDrag" @pointerup="finishDrag" title="点击选点，拖动设置朝向" id="map" aria-label="真实栅格地图，点击设置位置，拖动指定朝向"></canvas>
            <div id="replay" v-if="ui.compare">{{ comparison }}</div>
            <div id="mapHint">{{ liveManual?'真机遥控 · 地图未接入实时定位':ui.manual?'接管中 · 仅在已验证栅格内移动':ui.playing?'正在'+(simulated?'预演':'预览')+' · 空格暂停':'点击设置位置，拖动指定朝向' }}</div>
          </div>
          <div class="legend" :class="{plain:!ui.inflate}"><span>障碍物</span><span>未知区域</span><span>膨胀区</span><span>可通行</span><span>规划路径</span></div>
        </article>
        <aside>
          <article v-if="liveManual&&!simulated">
            <div class="bar"><h2>人工接管</h2><span class="tag">真机</span></div>
            <div class="content">
              <p>路径预览已暂停。遥控直接作用于真机，地图不显示实时位置。</p>
              <CaptureMotion/>
              <button id="returnTask" @click="liveManual=false">锁定并返回规划</button>
            </div>
          </article>
          <article v-else-if="!ui.manual">
            <div class="bar"><h2>路径规划</h2><span class="tag">{{ simulated?'本地平面仿真':'真机 · 离线规划' }}</span></div>
            <div class="content">
              <div class="row taskType">
                <button :aria-pressed="!draft.patrol" @click="selectMode(false)">单点导航</button>
                <button id="patrol" :aria-pressed="draft.patrol" @click="selectMode(true)">多点巡检</button>
              </div>
              <button class="point" id="start" :aria-pressed="!ui.active" @click="ui.active=0">起点 <output>{{ locationOf(draft.start) }}</output></button>
              <div class="stops">
                <div v-for="(goal,k) in goals" :key="k" class="station" :class="{arrived:k<progress}">
                  <button class="point" :id="k?'goal'+k:'goal'" :aria-pressed="ui.active===k+1" @click="ui.active=k+1">
                    {{ draft.patrol?'站点 '+(k+1):'终点' }} <output>{{ locationOf(goal) }}</output>
                  </button>
                  <div class="stationTools">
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
              <details>
                <summary>路径与显示设置 · 余量 {{ ui.pad }} cm</summary>
                <label for="pad">单侧余量 <output id="margin" v-text="ui.pad+' cm'" ></output></label>
                <input id="pad" type="range" min="0" max="15" v-model.number="ui.pad" aria-label="单侧余量厘米">
                <div class="layers">
                  <label><input type="checkbox" id="inflate" v-model="ui.inflate">膨胀区域</label>
                  <label><input type="checkbox" id="shape" v-model="ui.shape">机体轮廓</label>
                </div>
              </details>
              <div id="result" role="status" :class="{error:!count}">{{ count?'路径长度':ui.error }}<strong v-if="count">{{ ui.route.length.toFixed(2) }} m</strong></div>
              <div class="row">
                <button id="reset" @click="reset">{{ example?'恢复示例':'重置' }}</button>
                <button id="saveTask" :disabled="!key" @click="saveTask">保存草稿</button>
                <button id="save" :disabled="!count" @click="save"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5"/></svg>导出路径</button>
              </div>
              <small v-if="ui.saved" role="status">{{ ui.saved }}</small>
            </div>
          </article>
          <article v-else>
            <div class="bar"><h2>人工接管</h2><span class="tag">本地平面仿真</span></div>
            <div class="content">
              <p>从最近通过的栅格接管。返回时从当前位置重新规划剩余站点。</p>
              <MotionPad :sim="controls"/>
              <output role="status">{{ ui.failure || locationOf(ui.manual) }}</output>
              <button id="returnTask" @click="rejoin">返回任务并重新规划</button>
            </div>
          </article>
          <article v-if="!liveManual">
            <div class="bar"><h2>{{ simulated?'任务预演':'路径预览' }} · {{ progress }} / {{ goals.length }} 站</h2><output id="motion" v-text="motion"></output></div>
            <div class="content" v-if="!ui.manual">
              <label for="step">位姿 <output id="pose" v-text="ui.pose"></output></label>
              <input id="step" type="range" min="0" :value="ui.step" :max="Math.max(0,count-1)" :disabled="ui.playing||count<2" @input="seek(+$event.target.value)" aria-label="路径检查">
              <div class="row">
                <button id="stop" :disabled="!ui.state&&!ui.returning" @click="plan()">回到起点</button>
                <button v-if="simulated" id="takeover" :disabled="!count||ui.state?.done||!!ui.state?.wait" @click="takeover">人工接管</button>
                <button v-else-if="bench&&config.entry!=='sensors'" id="manualControl" @click="pause();drag=null;liveManual=true">人工接管</button>
                <button id="go" :disabled="count<2" @click="play">{{ button }}</button>
              </div>
              <p v-if="ui.returning&&!ui.state&&count" role="status">已重新规划剩余 {{ goals.length-progress }} 站，请核对路径。</p>
              <p>{{ simulated?'基于当前栅格和机体轮廓预演，不含动力学与实时避障。':'尚未接入真机定位与自主执行。这里只预览路径，不向设备下发指令。' }}</p>
              <button v-if="bench&&!simulated" id="rehearse" @click="bench.switchTo('sim')">用这张地图仿真预演</button>
              <a v-for="image in ui.images" :key="image.url" :href="image.url" :download="'station-'+image.station+'.png'">下载第 {{ image.station }} 站地图快照</a>
            </div>
          </article>
        </aside>
      </main>
    </Teleport>
  </div>
</template>
