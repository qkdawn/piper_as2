<script setup>
import {onMounted,onBeforeUnmount,ref,watch} from 'vue'

const props=defineProps(['layers','pose','path','state'])
const canvas=ref(null)
let resize

function draw(){
 const el=canvas.value
 if(!el)return
 const w=el.clientWidth,h=el.clientHeight,dpr=window.devicePixelRatio||1
 if(!w||!h)return
 if(el.width!==Math.round(w*dpr))el.width=Math.round(w*dpr)
 if(el.height!==Math.round(h*dpr))el.height=Math.round(h*dpr)
 const ctx=el.getContext('2d')
 ctx.setTransform(dpr,0,0,dpr,0,0)
 ctx.clearRect(0,0,w,h)
 const {grid:g,trajectory,plan}=props.layers
 if(!g||!props.pose?.slice(0,3).every(Number.isFinite))return
 const [x,y,yaw]=props.pose,s=Math.sin(yaw),c=Math.cos(yaw)
 const size=Math.min(w-24,h-62)
 if(size<=0)return
 const scale=size/(Math.max(g.w,g.h)*g.res)
 ctx.translate(w/2,h/2)
 // Map coordinates to a heading-up view. The map origin and yaw belong
 // to the costmap at sample time, independently of the current robot yaw.
 function xy([a,b]){
  return [scale*((a-x)*s-(b-y)*c),-scale*((a-x)*c+(b-y)*s)]
 }
 ctx.save()
 ctx.translate(...xy(g.origin))
 ctx.rotate(yaw-g.yaw-Math.PI/2)
 const gw=g.w*g.res*scale,gh=g.h*g.res*scale
 ctx.imageSmoothingEnabled=false
 ctx.fillStyle='#19384c'
 ctx.fillRect(0,-gh,gw,gh)
 ctx.drawImage(g.tile,0,-gh,gw,gh)
 ctx.restore()
 function line(points,color,width){
  if(!points?.length)return
  ctx.beginPath()
  for(const [u,v] of points)ctx.lineTo(u,v)
  ctx.strokeStyle=color;ctx.lineWidth=width;ctx.stroke()
 }
 for(let i=0;i<size/2;i+=scale){
  for(const pos of i?[i,-i]:[0]){
   line([[pos,-size/2],[pos,size/2]],'#b4dcff30',1)
   line([[-size/2,pos],[size/2,pos]],'#b4dcff30',1)
  }
 }
 ctx.save()
 ctx.beginPath();ctx.rect(-size/2,-size/2,size,size);ctx.clip()
 ctx.lineCap='round';ctx.lineJoin='round'
 if(plan&&props.path?.length){
  ctx.setLineDash([6,5]);line(props.path.map(xy),'#70a6ff',2.5);ctx.setLineDash([])
 }
 if(trajectory?.length){
  const arc=trajectory.map(xy)
  line(arc,'#092721',7);line(arc,'#43ec9d',3.5)
  ctx.beginPath();ctx.arc(...arc.at(-1),4,0,2*Math.PI);ctx.fillStyle='#43ec9d';ctx.fill()
 }
 // AS2 walking footprint from onboard/navigation/config/navigation.yaml.
 ctx.strokeStyle='#edfaff';ctx.lineWidth=1.6
 ctx.strokeRect(-.306*scale,-.485*scale,.612*scale,.961*scale)
 ctx.beginPath();ctx.moveTo(0,-11);ctx.lineTo(8,9);ctx.lineTo(0,5);ctx.lineTo(-8,9)
 ctx.closePath();ctx.fillStyle='#65e5ff';ctx.fill();ctx.strokeStyle='#081829';ctx.stroke()
 ctx.restore()
 ctx.fillStyle='#d0e5f7';ctx.font='12px system-ui';ctx.textAlign='center'
 ctx.fillText('前方 ↑',0,-size/2-10)
 const bar=Math.min(1,Math.max(g.w,g.h)*g.res)
 line([[-size/2,size/2+12],[-size/2+bar*scale,size/2+12]],'#c3dcef',2)
 ctx.textAlign='left';ctx.fillText(bar+' m',-size/2+bar*scale+6,size/2+16)
}
onMounted(()=>{resize=new ResizeObserver(draw);resize.observe(canvas.value);draw()})
watch(()=>[props.layers,props.pose,props.path],draw,{flush:'post'})
onBeforeUnmount(()=>resize?.disconnect())
</script>

<template>
 <section aria-label="局部规划器" class="local-planner">
  <header><b>局部规划</b><span>MPPI</span><small>{{layers.grid?(layers.grid.w*layers.grid.res).toFixed(1)+' × '+(layers.grid.h*layers.grid.res).toFixed(1)+' m':''}}</small></header>
  <div class="plot">
   <canvas ref="canvas" aria-label="机头朝上的局部代价地图与最优轨迹"/>
   <span v-if="!layers.grid||!pose">{{!state?.connected?'等待机载连接':!pose?'等待定位':'等待实时局部图'}}</span>
  </div>
  <footer>{{layers.trajectory&&layers.grid?'绿色实线为 MPPI 最优轨迹':state?.phase==='running'?'暂无实时预测轨迹':'等待巡检启动'}} · 白框为行走轮廓</footer>
 </section>
</template>

<style scoped>
.local-planner{display:grid;grid-template-rows:auto minmax(0,1fr) auto;min-height:0;min-width:0;background:#0e1f32;color:#edf6ff}
header,footer{display:flex;align-items:center;gap:9px;padding:9px 13px;font-size:12px}
header b{font-size:13px}
header span{color:#66edb2;font-weight:650}
header small{margin-left:auto;font-size:12px}
footer,header small,.plot span{color:#b2c9dd}
.plot{position:relative;display:grid;place-items:center;min-height:0}
canvas{position:absolute;inset:0;width:100%;height:100%}
</style>
