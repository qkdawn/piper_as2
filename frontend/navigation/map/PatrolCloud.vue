<script setup>
import Button from '../../shared/ui/Button.vue'
import {patrolPins,pinHeight} from './patrolPins.js'
import {computed,onBeforeUnmount,ref,shallowRef,watch} from 'vue'
import {Plane,Raycaster,Vector3} from 'three'
import CumulativeCloud from '../../perception/cloud/CumulativeCloud.vue'
import {projectTrack} from '../../perception/cloud/cloudTrack.js'
import {mapCloud} from '../../perception/cloud/pcd.js'

const props=defineProps(['id','staticPoints','staticStep','visible','stops','progress','selected','localization','pose','path','locked','adding'])
const emit=defineEmits(['select','pick'])
const frame=shallowRef(null),error=ref(''),retry=ref(0)
const cloud=ref(null),pins=patrolPins()
const robotView=computed(()=>{
 const loc=props.localization
 const position=loc?.sensorXYZ,heading=props.pose?.[2]
 if(!loc?.localized||loc.mapId!==props.id||!Array.isArray(position)||position.length!==3||
    !position.every(Number.isFinite)||!Number.isFinite(heading))return null
 return {position,heading}
})
const inside=computed(()=>cloud.value?.inside)
const editing=computed(()=>props.adding&&!inside.value)
const route=computed(()=>props.stops.every(Boolean)?props.stops.map(([x,y])=>[x,y,0]):[])
const stations=computed(()=>props.stops.map((point,i)=>{
 if(!point)return null
 const chosen=props.locked?props.progress.active===i:props.selected===i
 const color=i<props.progress.visited?'#54edc4':props.progress.active===i?'#ffbe54':props.locked?'#ffdf9e':chosen?'#2267f2':'#4588ed'
 return {point,color,chosen}
}))
watch(stations,items=>{
 pins.update(items)
 cloud.value?.refresh()
},{immediate:true})
onBeforeUnmount(pins.dispose)
watch([()=>props.id,()=>props.staticPoints,retry],async([id,count],_,cleanup)=>{
 const request=new AbortController()
 cleanup(()=>request.abort())
 error.value=''
 frame.value=null
 try{
  const xyz=await mapCloud(id,count,request.signal,'/sensors/maps/')
  if(!request.signal.aborted)frame.value={xyz,step:count?props.staticStep||0:0,cameraInit:false,mapFrame:true}
 }catch(e){if(!request.signal.aborted)error.value=e.message}
},{immediate:true})

// Nav2 goals and paths are planar. Project the same map XY plane both ways,
// including when the camera is tilted. A wall return is never a goal height.
const plane=new Plane(new Vector3(0,0,1),0)
function ground(event){
 const {camera,width,height}=cloud.value.projection
 const {left,top}=event.currentTarget.getBoundingClientRect()
 const ray=new Raycaster()
 ray.setFromCamera({x:2*(event.clientX-left)/width-1,y:1-2*(event.clientY-top)/height},camera)
 return ray.ray.intersectPlane(plane,new Vector3())
}
let start
watch([editing,()=>props.visible],()=>{start=null})
function begin(e){
 if(!editing.value||!cloud.value?.projection||e.button!==0||e.shiftKey||!e.target.closest('.taskCloud'))return
 const point=ground(e)
 if(!point)return
 e.stopPropagation()
 e.currentTarget.setPointerCapture(e.pointerId)
 start={point,id:e.pointerId,x:e.clientX,y:e.clientY}
}
function finish(e){
 if(!start||start.id!==e.pointerId)return
 const {point,x,y}=start
 start=null
 const end=ground(e)
 const yaw=end&&Math.hypot(e.clientX-x,e.clientY-y)>7?Math.atan2(end.y-point.y,end.x-point.x):null
 emit('pick',[point.x,point.y,yaw])
}
function marker([x,y,yaw],camera,width,height,z=0){
 const p=new Vector3(x,y,z).project(camera)
 if(!(p.z>=-1&&p.z<=1))return []
 let angle=null
 if(!z&&Number.isFinite(yaw)){
  const q=new Vector3(x+Math.cos(yaw)*.01,y+Math.sin(yaw)*.01,0).project(camera)
  angle=Math.atan2((p.y-q.y)*height,(q.x-p.x)*width)*180/Math.PI
 }
 return [{transform:'translate('+[(1+p.x)*width/2,(1-p.y)*height/2]+')',angle}]
}
</script>

<template>
 <div class="globalCloud" :class="{adding:editing}" @pointerdown.capture="begin" @pointerup="finish" @pointercancel="start=null" @lostpointercapture="start=null">
  <div v-if="!frame" class="empty" role="status">
   {{error||'正在读取三维地图…'}} <Button variant="outline" size="sm" v-if="error" @click="retry++">重试</Button>
  </div>
  <CumulativeCloud v-else ref="cloud" toolbar="#patrolCloudTools" :frame="frame" :robot-view="robotView" :paused="!visible" :decoration="pins.group">
   <template #overlay="{camera,width,height}">
    <svg v-if="camera" class="projection" aria-label="全局路径、巡检点与机载定位">
     <path v-if="!locked&&route.length>1" :d="projectTrack(route,camera,width,height).path"
       stroke="#79b4ff" stroke-dasharray="6 6" stroke-linecap="round" stroke-width="2" fill="none"/>
     <path v-if="path.length" :d="projectTrack(path.map(([x,y])=>[x,y,0]),camera,width,height).path"
       stroke="#70a6ff" stroke-width="4" fill="none"/>
     <template v-for="(stop,i) in stations" :key="i">
      <g v-for="m in stop?marker(stop.point,camera,width,height,pinHeight):[]" :key="i" :transform="m.transform"
         :class="{editable:editing}" @click.stop="editing&&emit('select',i)">
       <title>巡检点 {{i+1}}</title>
       <circle v-if="stop.chosen" cy="-21" r="19" :fill="stop.color" fill-opacity=".35"/>
       <path d="M-6 -9a14 14 0 1 1 12 0L0 0Z" stroke-linejoin="round" stroke-width="2"
         :fill="stop.chosen||locked?stop.color:'#f4f8ff'" :stroke="stop.chosen||locked?'white':stop.color"/>
       <text text-anchor="middle" y="-17" :fill="locked?'#14293e':stop.chosen?'white':'#144aa2'" font-weight="600" font-size="12">{{i+1}}</text>
      </g>
     </template>
     <g v-for="m in !inside&&pose?marker(pose,camera,width,height):[]" key="pose" :transform="m.transform">
      <title>AS2 机载定位</title>
      <circle r="10" fill="#166aff" stroke="white" stroke-width="2"/>
      <path v-if="m.angle!==null" :transform="'rotate('+m.angle+')'" d="M18 0L-5 -6L-2 0L-5 6Z" fill="white" stroke="#166aff"/>
     </g>
    </svg>
   </template>
  </CumulativeCloud>
 </div>
</template>

<style scoped>
.globalCloud,.projection{position:absolute;inset:0;width:100%;height:100%}
.projection{pointer-events:none;filter:drop-shadow(0 1px 2px #00162b88)}
.adding :deep(.taskCloud){cursor:crosshair;touch-action:none}
.editable{pointer-events:auto;cursor:pointer}
</style>
