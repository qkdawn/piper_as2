<script setup>
import {computed,onMounted,reactive,ref,shallowRef,watchEffect} from 'vue'
import {chart,onboardGrid} from '../../shared/renderers/map.js'
import {routeProgress,waypoint} from '../patrol/patrol.js'
import RouteOverlay from './RouteOverlay.vue'
import LocalLayers from './LocalLayers.vue'
import MapTools from './MapTools.vue'

const props=defineProps(['grid','state','route','pose','path','locked','task','selected'])
const emit=defineEmits(['pick','select','edit','remove','swap'])
const canvas=ref(null),markers=shallowRef([])
const map=computed(()=>onboardGrid(props.grid))
const ui=reactive({tool:'pick',cursor:''})
const options=reactive({maxZoom:8,markers:points=>{markers.value=points}})
const layers=shallowRef({plan:true})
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
  <div class="viewport">
    <canvas ref="canvas" :data-tool="locked?'pan':ui.tool" :data-grid-width="grid.width" :data-grid-height="grid.height"
      :aria-label="locked?'巡检地图，拖动平移，滚轮缩放':'点击地图添加巡检点，拖动设置朝向，滚轮缩放'"/>
    <RouteOverlay v-if="!locked" :markers="markers" :route="route" :selected="selected"
      :editable="ui.tool==='pick'" :project-back="point=>mapper.meter(point)" :contains="map.contains"
      @select="emit('select',$event)" @edit="(i,patch)=>emit('edit',i,patch)" @remove="emit('remove',$event)"
      @swap="(from,to)=>emit('swap',from,to)"/>
    <LocalLayers :state="state" @update="layers=$event"/>
    <MapTools v-model:tool="ui.tool" :manual="locked" @magnify="mapper.magnify($event)" @fit="mapper.fit()"/>
    <span class="cursor">{{ui.cursor}}</span>
  </div>
</template>

<style scoped>
.viewport{position:relative;overflow:hidden;min-width:0;min-height:0;background:#101f34}
canvas{position:absolute;inset:0;width:100%;height:100%;touch-action:none;cursor:crosshair}
canvas[data-tool=pan]{cursor:grab}
canvas[data-tool=pan]:active{cursor:grabbing}
.cursor{position:absolute;bottom:12px;left:12px;color:#c6d9eb;font:12px monospace;pointer-events:none}
</style>
