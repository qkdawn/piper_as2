<script setup>
import {computed, shallowReactive, shallowRef, watch, useTemplateRef, onMounted, onBeforeUnmount} from 'vue'
import {useEventListener, useResizeObserver} from '@vueuse/core'
import {body, angle, headings, create, walkTracker} from '../services/planner.js'
import css from '../../../web/walk/style.css?inline'

const {map}=defineProps({map:{type:Object,required:true}})
const host=useTemplateRef('host')
const surface=useTemplateRef('surface')
const root=shallowRef(null)
let canvas,ctx
onMounted(()=>{
  const sheet=new CSSStyleSheet()
  sheet.replaceSync(css)
  root.value=host.value.attachShadow({mode:'open'})
  root.value.adoptedStyleSheets=[sheet]
})
watch(surface,element=>{
  if(!element)return
  canvas=element
  ctx=canvas.getContext('2d')
  reset()
},{flush:'post'})
useResizeObserver(surface,()=>{if(p)draw()})
useEventListener(document,'visibilitychange',visibility)
onBeforeUnmount(pause)

const {width:w,height:h,resolution:r,pixels,replay}=map
const scale=r*100+' cm / 格'
const example=map.version==="94b751297c79c6004d5a79c9e0dd1e6f95382db7851933f02f64084edac89abb";
const comparison=replay?"紫色候选 · 灰色轨迹 · 相差 "+(100*Math.hypot(...replay.xy.map((v,k)=>v-replay.prior[k]))).toFixed(1)+" cm":"";
let p,points,drag,view,controller,frame,previous;
const labels={start:"起点",goal:"终点"};
const ui=shallowReactive({route:{path:[]},pad:3,compare:false,inflate:true,shape:true,full:!example,
  playing:false,state:null,step:0,error:"",failure:""});
const count=computed(()=>ui.route.path.length);
const button=computed(()=>ui.playing?"暂停":ui.state?.done?"重新播放":ui.state?"继续播放":"播放路径");
const motion=computed(()=>{
  if(!ui.state)return ui.failure||(count.value>1?"待命":"—");
  const label=ui.state.done?"已完成":ui.playing?"播放中":"暂停";
  return label+" · "+ui.state.distance.toFixed(2)+" m";
});
watch(()=>ui.pad,rebuild)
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
function seek(step){
  pause();
  controller=ui.state=null;
  ui.failure="";
  ui.step=step;
  draw();
}
function animate(now){
  if(!ui.playing)return;
  let remaining=Math.min((now-previous)/1000,.1);
  previous=now;
  while(remaining>0&&!ui.state.done){
    const dt=Math.min(remaining,.02);
    ui.state=controller.tick(dt);
    remaining-=dt;
  }
  ui.step=ui.state.index;
  if(ui.state.done)pause();
  else frame=requestAnimationFrame(animate);
  draw();
}
function play(){
  if(ui.playing)return pause();
  if(!ui.state||ui.state.done){
    try{controller=walkTracker(p,ui.route.path);}
    catch(err){seek(0);ui.failure=err.message;return;}
    ui.state=controller.snapshot();
  }
  ui.playing=true;previous=performance.now();
  frame=requestAnimationFrame(animate);
}
function visibility(){if(document.hidden)pause()}
function rebuild(){
  p=create(map,ui.pad/100);
  paintGrid();
  plan();
}
function reset(){
  points={start:{i:example?7044:-1,a:null},goal:{i:example?9847:-1,a:null}};
  ui.active=example?"goal":"start";
  ui.full=!example;
  if(ui.pad===3)rebuild();
  else ui.pad=3;
}
function plan(){
  const {start,goal}=points;
  let error="";
  for(const k of ["start","goal"]){
    const {i,a}=points[k], name=k==="start"?"起点":"终点";
    ui[k]=i<0?"待选择":
      p.world(i).map(v=>v.toFixed(3)).join(", ")+" m"+(a===null?"":" · "+a*360/headings+"°");
    if(error) continue;
    if(i<0) error="请选择"+name;
    else if(pixels[i]!==254) error=name+(pixels[i]===127?"在未知区":"在障碍物上");
    else if(!p.count[i]) error=name+"在膨胀区";
    else if(a!==null&&!p.fits(i,a)) error=name+"朝向受阻，请单击自动选朝向";
  }
  ui.route=error?{path:[]}:p.search(start.i,goal.i,start.a,goal.a);
  ui.error=error||"起终点不连通";
  seek(0);
}
function draw(){
  const {state,route,full}=ui;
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
  const path=route.path, j=ui.step, pose=path[j];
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
  for(const [k,color,label] of [["start","#06836e","起"],["goal","#cd541e","终"]]){
    if(points[k].i<0)continue;
    const [x,y]=screen(points[k].i);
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
  if(!view||!e.isPrimary||e.button!==0)return;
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
  points[ui.active]={i,a};
  if(ui.active==="start"&&p.poses(i,a).length)ui.active="goal";
  plan();
};
function save(){
  const route=ui.route;
  if(!route.path.length)return;
  const data={offline_only:true,map_sha256:map.version,frame:"map",resolution:r,origin:map.origin,
    body_m:body,margin_m:p.pad,length_m:route.length,poses:route.path.map(({xy,yaw})=>({xy_m:xy,yaw_rad:yaw}))};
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
    <Teleport v-if="root" :to="root">
      <main id="routePlanner">
        <article class="mapCard">
          <div class="bar">
            <h2>栅格地图</h2><small id="scale" v-text="scale"></small>
            <button id="compare" :hidden="!comparison" :aria-pressed="ui.compare" @click="ui.compare=!ui.compare">定位对比</button>
            <button id="zoom" :disabled="!example" @click="ui.full=!ui.full" v-text="ui.full?'放大路径':'查看全图'"></button>
          </div>
          <div class="mapArea">
            <canvas ref="surface" @pointerdown="startDrag" @pointermove="moveDrag"
              @pointercancel="cancelDrag" @pointerup="finishDrag" title="点击选点，拖动设置朝向" id="map" aria-label="真实栅格地图，点击设置位置，拖动指定朝向"></canvas>
            <div id="replay" :hidden="!ui.compare" v-text="comparison"></div>
          </div>
          <div class="legend" :class="{plain:!ui.inflate}"><span>障碍物</span><span>未知区域</span><span>膨胀区</span><span>可通行</span><span>规划路径</span></div>
        </article>
        <aside>
          <article>
            <div class="bar"><h2>路径规划</h2><span class="tag">离线</span></div>
            <div class="content">
              <button v-for="(name,id) in labels" :key="id" class="point" :id="id" :aria-pressed="ui.active===id" @click="ui.active=id">{{ name }} <output v-text="ui[id]"></output></button>
              <label for="pad">单侧余量 <output id="margin" v-text="ui.pad+' cm'" ></output></label>
              <input id="pad" type="range" min="0" max="15" v-model.number="ui.pad" aria-label="单侧余量厘米">
              <div class="layers">
                <label><input type="checkbox" id="inflate" v-model="ui.inflate">膨胀区域</label>
                <label><input type="checkbox" id="shape" v-model="ui.shape">机体轮廓</label>
              </div>
              <div id="result" role="status" :class="{error:!count}">{{ count?'路径长度':ui.error }}<strong v-if="count">{{ ui.route.length.toFixed(2) }} m</strong></div>
              <div class="row">
                <button id="reset" @click="reset">恢复示例</button>
                <button id="save" :disabled="!count" @click="save"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5"/></svg>导出路径</button>
              </div>
            </div>
          </article>
          <article>
            <div class="bar"><h2>路径预览</h2><output id="motion" v-text="motion"></output></div>
            <div class="content">
              <label for="step">位姿 <output id="pose" v-text="ui.pose"></output></label>
              <input id="step" type="range" min="0" :value="ui.step" :max="Math.max(0,count-1)" :disabled="ui.playing||count<2" @input="seek(+$event.target.value)" aria-label="路径检查">
              <div class="row"><button id="stop" :disabled="!ui.state" @click="seek(0)">回到起点</button><button id="go" :disabled="count<2" @click="play" v-text="button"></button></div>
            </div>
          </article>
        </aside>
      </main>
    </Teleport>
  </div>
</template>
