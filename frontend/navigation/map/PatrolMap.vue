<script setup>
import {computed,nextTick,onMounted,reactive,ref,shallowRef,watchEffect} from 'vue'
import {chart,onboardGrid} from '../../shared/renderers/map.js'
import {routeProgress,waypoint} from '../patrol/patrol.js'
import RouteOverlay from './RouteOverlay.vue'
import LocalPlanner from './LocalPlanner.vue'
import PatrolCamera from './PatrolCamera.vue'
import LocalLayers from './LocalLayers.vue'
import {SvgIcon} from '../../app/workspace.js'
import {useDevice} from '../../communication/device'
import CameraPane from '../../shared/components/CameraPane.vue'
import ViewDeck from '../../shared/components/ViewDeck.vue'
import MapTools from './MapTools.vue'

const props=defineProps(['grid','state','route','pose','path','locked','task','selected'])
const emit=defineEmits(['pick','select','edit'])
const canvas=ref(null),markers=shallowRef([])
const map=computed(()=>onboardGrid(props.grid))
const ui=reactive({tool:'pick',cursor:''})
const deck=ref(null),overlay=ref(null)
defineExpose({orient(){
  ui.tool='pick'
  deck.value.reveal('global')
  nextTick(()=>overlay.value?.orient())
}})
const options=reactive({background:'#101d2f',maxZoom:8,markers:points=>{markers.value=points}})
const planner=computed(()=>{
 const view=props.state?.connected?props.state.localView:null
 return view?.planner || (view?.fan?'MPPI':'')
})
const layers=shallowRef({plan:true})
const device=useDevice()
const local=ref(null)
const globalVisible=ref(true)
const views=[
 {id:'global',label:'全局规划'},
 {id:'local',label:'局部规划'},
 {id:'camera',label:'前置相机'},
 {id:'external',label:'外接相机',hidden:true}
]
let mapper

function pick([x,y,a]){
  if(props.locked||!map.value.contains([x,y]))return
  emit('pick',+x.toFixed(3),+y.toFixed(3),a==null?null:Math.round(a*180/Math.PI))
}
function editorPoint([x,y,yaw]){
  if(!Number.isFinite(x)||!Number.isFinite(y))return null
  return waypoint([x,y,Number.isFinite(yaw)?yaw:null])
}
onMounted(()=>{
  mapper=chart(canvas.value,ui,options,pick)
  watchEffect(()=>{
    if(!globalVisible.value)return
    const {task,pose,path,route,locked}=props
    const {visited,active}=routeProgress(task||{})
    mapper.update({map:map.value,pose,path:layers.value.plan?path:[],localView:layers.value,completed:visited,waypoint_index:active},
      null,task?.waypoints||route.map(editorPoint),!locked)
  })
})
</script>

<template>
 <ViewDeck ref="deck" storage-key="patrol" :views="views" default-layout="main" toolbar="#plannerLayout"
   @visibility-change="globalVisible=$event.includes('global')">
  <template #global>
   <div class="viewport">
    <canvas ref="canvas" :data-tool="locked?'pan':ui.tool" :data-grid-width="grid.width" :data-grid-height="grid.height"
      :aria-label="locked?'巡检地图，拖动平移，滚轮缩放':'点击地图添加巡检点，拖动设置朝向，滚轮缩放'"/>
    <RouteOverlay ref="overlay" v-if="!locked" :markers="markers" :route="route" :selected="selected"
      :editable="ui.tool==='pick'" :project-back="point=>mapper.meter(point)" :contains="map.contains"
      @select="emit('select',$event)" @edit="(i,patch)=>emit('edit',i,patch)"/>
    <LocalLayers :planner="planner" :state="state" @update="layers=$event"/>
    <span class="cursor">{{ui.cursor}}</span>
   </div>
  </template>
  <template #global-tools>
   <MapTools v-model:tool="ui.tool" :manual="locked" @magnify="mapper.magnify($event)" @fit="mapper.fit()"/>
  </template>
  <template #local="{visible}">
   <LocalPlanner ref="local" :visible="visible" :planner="planner" :state="state" :layers="layers" :pose="pose" :path="layers.plan?path:[]"/>
  </template>
  <template #local-tools>
   <button v-if="layers.cylinders" type="button" @click="local?.sideView()">侧视</button>
   <button type="button" title="视角复位" aria-label="视角复位" @click="local?.reset()"><SvgIcon name="reset"/></button>
  </template>
  <template #camera="{visible}">
   <CameraPane bare :connected="device.connected&&visible"/>
  </template>
  <template #external="{visible}">
   <PatrolCamera :visible="visible"/>
  </template>
 </ViewDeck>
</template>

<style scoped>
.mapZoom{position:static;flex-direction:row;gap:6px;border:none;padding:0;background:none;box-shadow:none}
.mapZoom :deep(button){padding:0;font-size:17px}
.viewport{container-type:size;position:relative;overflow:hidden;min-width:0;min-height:0;background:#101d2f}
canvas{position:absolute;inset:0;width:100%;height:100%;touch-action:none;cursor:crosshair}
canvas[data-tool=pan]{cursor:grab}
canvas[data-tool=pan]:active{cursor:grabbing}
.cursor{position:absolute;bottom:12px;left:12px;color:#c6d9eb;font:12px monospace;pointer-events:none}
</style>
