<script setup>
import {ref,shallowRef,watch} from 'vue'
import {Plane,Raycaster,Vector3} from 'three'
import CumulativeCloud from '../../perception/cloud/CumulativeCloud.vue'
import {projectTrack} from '../../perception/cloud/cloudTrack.js'
import {mapCloud} from '../../perception/cloud/pcd.js'

const props=defineProps(['id','staticPoints','staticStep','stacked','visible','stops','progress','selected','pose','path','locked'])
const emit=defineEmits(['select','pick'])
const frame=shallowRef(null),error=ref(''),retry=ref(0),picking=ref(false)
watch([()=>props.visible,()=>props.locked],()=>{picking.value=false})
watch([()=>props.id,()=>props.staticPoints,retry],async([id,count],_,cleanup)=>{
 const request=new AbortController()
 cleanup(()=>request.abort())
 error.value=''
 frame.value=null
 try{
  const xyz=await mapCloud(id,count,request.signal,'/sensors/maps/')
  if(!request.signal.aborted)frame.value={xyz,step:count?props.staticStep||0:0,cameraInit:false}
 }catch(e){if(!request.signal.aborted)error.value=e.message}
},{immediate:true})

// Nav2 goals and paths are planar. Project the same map XY plane both ways,
// including when the camera is tilted. A wall return is never a goal height.
const plane=new Plane(new Vector3(0,0,1),0)
function pick(event,camera){
 const {left,top,width,height}=event.currentTarget.getBoundingClientRect()
 const ray=new Raycaster()
 ray.setFromCamera({x:2*(event.clientX-left)/width-1,y:1-2*(event.clientY-top)/height},camera)
 const p=ray.ray.intersectPlane(plane,new Vector3())
 if(p)emit('pick',[p.x,p.y])
 picking.value=false
}
function marker([x,y,yaw],camera,width,height){
 const p=new Vector3(x,y,0).project(camera)
 if(!(p.z>=-1&&p.z<=1))return []
 let angle=null
 if(Number.isFinite(yaw)){
  const q=new Vector3(x+Math.cos(yaw)*.01,y+Math.sin(yaw)*.01,0).project(camera)
  angle=Math.atan2((p.y-q.y)*height,(q.x-p.x)*width)*180/Math.PI
 }
 return [{transform:'translate('+[(1+p.x)*width/2,(1-p.y)*height/2]+')',angle}]
}
</script>

<template>
 <div class="globalCloud" :class="{stacked}" @keydown.esc="picking=false">
  <div v-if="!frame" class="empty" role="status">
   {{error||'正在读取三维地图…'}} <button v-if="error" @click="retry++">重试</button>
  </div>
  <CumulativeCloud v-else :frame="frame" :paused="!visible">
   <button v-if="!locked" :aria-pressed="picking" title="点击地图平面添加巡检点，朝向可在二维地图调整" @click="picking=!picking">
    {{picking?'取消选点':'添加巡检点'}}
   </button>
   <template #overlay="{camera,width,height}">
    <svg v-if="camera" class="projection" :class="{picking}" aria-label="全局路径、巡检点与机载定位"
         @click="picking&&pick($event,camera)">
     <path v-if="path.length" :d="projectTrack(path.map(([x,y])=>[x,y,0]),camera,width,height).path"
       stroke="#70a6ff" stroke-width="4" fill="none"/>
     <template v-for="(stop,i) in stops" :key="i">
      <g v-for="m in stop?marker(stop,camera,width,height):[]" :key="i" :transform="m.transform"
         :class="{editable:!locked}" @click.stop="!locked&&emit('select',i)">
       <title>巡检点 {{i+1}}</title>
       <circle v-if="locked?progress.active===i:selected===i" r="17" stroke="white" stroke-width="2" fill="#1d75e9"/>
       <circle r="13" :fill="i<progress.visited?'#54edc4':i===progress.active?'#ffbe54':'#ffdf9e'" stroke="#14293e"/>
       <path v-if="m.angle!==null" :transform="'rotate('+m.angle+')'" d="M13 -5L24 0L13 5Z" fill="#ffdf9e" stroke="#14293e"/>
       <text text-anchor="middle" y="4" fill="#14293e" font-weight="600" font-size="12">{{i+1}}</text>
      </g>
     </template>
     <g v-for="m in pose?marker(pose,camera,width,height):[]" key="pose" :transform="m.transform">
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
.projection.picking{pointer-events:auto;cursor:crosshair}
.editable{pointer-events:auto;cursor:pointer}
.globalCloud :deep(.cloudBar){top:56px;left:12px;right:12px;gap:6px}
.globalCloud.stacked :deep(.cloudBar){top:12px}
.globalCloud :deep(.cloudBar button:first-child){margin-left:0}
</style>
