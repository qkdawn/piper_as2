<script setup>
import {computed,onMounted,reactive,ref,shallowRef,watchEffect} from 'vue'
import {chart,onboardGrid} from '../../shared/renderers/map.js'
import {routeProgress,waypoint} from '../patrol/patrol.js'
import RouteOverlay from './RouteOverlay.vue'
import LocalPlanner from './LocalPlanner.vue'
import PatrolCamera from './PatrolCamera.vue'
import LocalLayers from './LocalLayers.vue'
import {SvgIcon} from '../../app/workspace.js'
import MapTools from './MapTools.vue'

const props=defineProps(['grid','state','route','pose','path','locked','task','selected'])
const emit=defineEmits(['pick','select','edit','remove','swap'])
const canvas=ref(null),markers=shallowRef([])
const map=computed(()=>onboardGrid(props.grid))
const ui=reactive({tool:'pick',cursor:''})
const options=reactive({background:'#151e29',maxZoom:8,markers:points=>{markers.value=points}})
const planner=computed(()=>{
 const view=props.state?.connected?props.state.localView:null
 return view?.planner || (view?.fan?'MPPI':'')
})
const layers=shallowRef({plan:true})
const split=ref(true)
const camera=ref(true)
const focus=ref('')
function expand(pane){
 focus.value=focus.value?'':pane
}
let mapper

function pick([x,y,a]){
  if(props.locked||!map.value.contains([x,y]))return
  emit('pick',+x.toFixed(3),+y.toFixed(3),a==null?null:Math.round(a*180/Math.PI))
}
function editorPoint([x,y,yaw]){
  // Numeric fields can be empty while editing. Preserve subsequent station numbers.
  if(!Number.isFinite(x)||!Number.isFinite(y))return null
  return waypoint([x,y,Number.isFinite(yaw)?yaw:null])
}
onMounted(()=>{
  mapper=chart(canvas.value,ui,options,pick)
  watchEffect(()=>{
    const {task,pose,path,route,locked}=props
    const {visited,active}=routeProgress(task||{})
    mapper.update({map:map.value,pose,path:layers.value.plan?path:[],localView:layers.value,completed:visited,waypoint_index:active},
      null,task?.waypoints||route.map(editorPoint),!locked)
  })
})
</script>

<template>
 <div class="planner" @keydown.esc="focus=''">
  <Teleport to="#plannerLayout" defer>
   <button type="button" :aria-pressed="split" @click="focus='';split=!split">双视图</button>
   <button type="button" :aria-pressed="camera&&split" @click="focus='';camera=!split||!camera;split=true">实拍</button>
  </Teleport>
  <div class="planner-views" :class="{dual:split,live:split&&camera,focused:focus}">
   <div class="viewport" :class="{expanded:focus==='global'}">
    <canvas ref="canvas" :data-tool="locked?'pan':ui.tool" :data-grid-width="grid.width" :data-grid-height="grid.height"
      :aria-label="locked?'巡检地图，拖动平移，滚轮缩放':'点击地图添加巡检点，拖动设置朝向，滚轮缩放'"/>
    <RouteOverlay v-if="!locked" :markers="markers" :route="route" :selected="selected"
      :editable="ui.tool==='pick'" :project-back="point=>mapper.meter(point)" :contains="map.contains"
      @select="emit('select',$event)" @edit="(i,patch)=>emit('edit',i,patch)" @remove="emit('remove',$event)"
      @swap="(from,to)=>emit('swap',from,to)"/>
    <div class="viewHead">
     <span class="viewCaption">全局规划</span>
     <div class="viewTools">
      <MapTools v-model:tool="ui.tool" :manual="locked" @magnify="mapper.magnify($event)" @fit="mapper.fit()"/>
      <button v-if="split" type="button" :title="focus?'恢复布局':'放大全局规划'" @click="expand('global')">
       <SvgIcon :name="focus?'focus':'expand'"/>
      </button>
     </div>
    </div>
    <LocalLayers :planner="planner" :state="state" @update="layers=$event"/>
    <span class="cursor">{{ui.cursor}}</span>
   </div>
   <LocalPlanner v-if="split" :class="{expanded:focus==='local'}" :planner="planner" :state="state" :layers="layers" :pose="pose" :path="layers.plan?path:[]">
    <button type="button" :title="focus?'恢复布局':'放大局部规划'" @click="expand('local')"><SvgIcon :name="focus?'focus':'expand'"/></button>
   </LocalPlanner>
   <PatrolCamera v-if="split&&camera" :class="{expanded:focus==='camera'}">
    <button type="button" :title="focus?'恢复布局':'放大前置相机'" @click="expand('camera')"><SvgIcon :name="focus?'focus':'expand'"/></button>
   </PatrolCamera>
  </div>
 </div>
</template>

<style scoped>
.planner{container-type:inline-size;display:grid;min-height:0;min-width:0;background:#303a47}
.planner-views.focused>:not(.expanded){visibility:hidden}
.planner-views.focused>.expanded{position:absolute;inset:0;grid-area:auto;z-index:3}
.planner-views{position:relative;display:grid;gap:1px;min-height:0;min-width:0;grid-template-rows:minmax(0,1fr)}
.planner-views.dual{grid-template-columns:minmax(0,3fr) minmax(300px,2fr)}
.planner-views.live{grid-template-columns:minmax(0,11fr) minmax(0,9fr);grid-template-rows:minmax(0,54fr) minmax(0,46fr)}
.live :deep(.patrol-camera){grid-column:1/-1;grid-row:2}
.viewport .mapZoom{position:static;flex-direction:row;gap:6px;border:none;padding:0;background:none;box-shadow:none}
.viewport :deep(.mapZoom button){padding:0;font-size:17px}
.planner-views :deep(.viewCaption){white-space:nowrap;color:#f0f5fc;text-shadow:0 1px 4px #101d2f}
@container (max-width:760px){
 .planner-views.dual:not(.live){grid-template-columns:minmax(0,1fr);grid-template-rows:minmax(0,1fr) minmax(0,1fr)}
}
@container (max-width:680px){
 .planner-views.live{grid-template-columns:minmax(0,1fr);grid-template-rows:repeat(3,minmax(0,1fr))}
 .live :deep(.patrol-camera){grid-row:3}
}
.viewport{container-type:size;position:relative;overflow:hidden;min-width:0;min-height:0;background:#151e29}
canvas{position:absolute;inset:0;width:100%;height:100%;touch-action:none;cursor:crosshair}
canvas[data-tool=pan]{cursor:grab}
canvas[data-tool=pan]:active{cursor:grabbing}
.cursor{position:absolute;bottom:12px;left:12px;color:#c6d9eb;font:12px monospace;pointer-events:none}
</style>
