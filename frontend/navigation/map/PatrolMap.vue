<script setup>
import {computed,nextTick,onMounted,reactive,ref,shallowRef,watchEffect} from 'vue'
import {useEventListener} from '@vueuse/core'
import {chart,onboardGrid} from '../../shared/renderers/map.js'
import {darkView} from '../../shared/renderers/viewTheme.js'
import {routeProgress,waypoint} from '../patrol/patrol.js'
import {useRoutePreview} from './routePreview.js'
import RouteOverlay from './RouteOverlay.vue'
import LocalPlanner from './LocalPlanner.vue'
import PatrolCamera from './PatrolCamera.vue'
import LocalLayers from './LocalLayers.vue'
import {SvgIcon} from '../../app/workspace.js'
import {useDevice} from '../../communication/device'
import CameraPane from '../../shared/components/CameraPane.vue'
import ViewDeck from '../../shared/components/ViewDeck.vue'
import MapTools from './MapTools.vue'
import PatrolCloud from './PatrolCloud.vue'

const props=defineProps(['library','grid','state','route','pose','path','locked','task','selected','cloudMap'])
const visible=ref([])
const mapVisible=computed(()=>visible.value.includes('global')||visible.value.includes('cloud'))
const stops=computed(()=>props.task?.waypoints||props.route.map(editorPoint))
const progress=computed(()=>routeProgress(props.task||{}))
const emit=defineEmits(['pick','select','edit'])
const canvas=ref(null),markers=shallowRef([])
const map=computed(()=>onboardGrid(props.grid))
const ui=reactive({tool:'pick',cursor:''})
const adding=computed(()=>!props.locked&&ui.tool==='pick')
useEventListener(window,'keydown',event=>{
  if(event.key==='Escape'&&mapVisible.value&&!document.querySelector('dialog[open]'))ui.tool='pan'
})
const deck=ref(null),overlay=ref(null)
defineExpose({dismiss:()=>overlay.value?.dismiss(),contains:xy=>map.value.contains(xy),startPick(){
  ui.tool='pick'
  deck.value.reveal('global')
},orient(){
  ui.tool='pick'
  deck.value.reveal('global')
  nextTick(()=>overlay.value?.orient())
}})
const options=reactive({maxZoom:8,get background(){return darkView.value?'#16181b':undefined},markers:points=>{markers.value=points}})
const {paths,status,replan}=useRoutePreview(props,computed(()=>props.library?[]:stops.value))
const planner=computed(()=>{
 const view=props.state?.connected?props.state.localView:null
 return view?.planner || (view?.fan?'MPPI':'')
})
const layers=shallowRef({plan:true})
const device=useDevice()
const local=ref(null)
const previewPaths=computed(()=>layers.value.plan?paths.value:[])
const views=computed(()=>[
 {id:'global',label:'全局规划'},
 {id:'local',label:'局部规划'},
 ...(props.cloudMap?[{id:'cloud',label:'全局点云'}]:[]),
 {id:'camera',label:'前置相机'},
 {id:'external',label:'外接相机',hidden:true}
])
let mapper

function pick([x,y,a]){
  if(!adding.value||!map.value.contains([x,y]))return
  emit('pick',+x.toFixed(3),+y.toFixed(3),a==null?null:Math.round(a*180/Math.PI))
}
function editorPoint([x,y,yaw]){
  if(!Number.isFinite(x)||!Number.isFinite(y))return null
  return waypoint([x,y,Number.isFinite(yaw)?yaw:null])
}
onMounted(()=>{
  mapper=chart(canvas.value,ui,options,pick)
  watchEffect(()=>{
    if(!visible.value.includes('global'))return
    const {pose,path,locked}=props
    const {visited,active}=progress.value
    mapper.update({map:map.value,pose,previewPaths:previewPaths.value,path:layers.value.plan?path:[],localView:layers.value,completed:visited,waypoint_index:active},
      null,stops.value,!locked)
  })
})
</script>

<template>
 <ViewDeck ref="deck" storage-key="patrol" :views="views" default-layout="main" toolbar="#plannerLayout"
   @visibility-change="visible=$event">
  <template #global>
    <div class="viewport">
     <canvas ref="canvas" :data-tool="locked?'pan':ui.tool" :data-grid-width="grid.width" :data-grid-height="grid.height"
       :aria-label="adding?'点击地图添加巡检点，拖动设置朝向，滚轮缩放':'巡检地图，拖动平移，滚轮缩放'"/>
     <RouteOverlay :catalog="library&&selected<0" :hide-links="true" ref="overlay" v-if="!locked" :markers="markers" :route="route" :selected="selected"
       :editable="ui.tool==='pick'" :project-back="point=>mapper.meter(point)" :contains="map.contains"
       @select="emit('select',$event)" @edit="(i,patch)=>emit('edit',i,patch)"/>
     <LocalLayers :planner="planner" :state="state" @update="layers=$event"/>
     <span class="cursor">{{ui.cursor}}</span>
    </div>
  </template>
  <template #cloud="{visible:shown}">
    <div class="viewport">
     <PatrolCloud :preview-paths="previewPaths" :key="cloudMap.id" :id="cloudMap.id" :static-points="cloudMap.staticPoints"
       :static-step="cloudMap.staticStep" :visible="shown" :stops="stops" :progress="progress" :selected="selected"
       :pose="pose" :localization="state?.runtime?.localization" :path="layers.plan?path:[]" :locked="locked" :adding="adding"
       @select="emit('select',$event)" @pick="pick"/>
    </div>
  </template>
  <template #cloud-tools><div id="patrolCloudTools"></div></template>
  <template #global-tools>
   <MapTools zoom-only @magnify="mapper.magnify($event)" @fit="mapper.fit()"/>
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
 <Teleport defer to="#plannerLayout">
  <span v-if="mapVisible&&!locked" class="viewTools">
   <span v-if="layers.plan&&status" class="previewStatus" role="status" :title="status">{{status}}</span>
   <button v-if="!library&&layers.plan&&state?.pathPreview&&state.available&&stops.length>1" type="button"
     title="重新规划点位间路径" aria-label="重新规划点位间路径" @click="replan"><SvgIcon name="reset"/></button>
   <button class="addStops" type="button" role="switch" :aria-checked="adding"
     :title="adding?'点击连续添加，拖动指定朝向，按 Esc 退出':'在地图上点击添加点位'" @click="ui.tool=adding?'pan':'pick'">
    添加点位<span aria-hidden="true"></span>
   </button>
  </span>
 </Teleport>
</template>

<style scoped>
.previewStatus{max-width:20em;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;font-size:12px}
.addStops span{display:flex;align-items:center;width:28px;height:17px;border-radius:10px;background:#8995a6;transition:background .15s}
.addStops span::before{content:'';width:13px;height:13px;margin-left:2px;border-radius:50%;background:white;box-shadow:0 1px 3px #0003;transition:transform .15s}
.addStops[aria-checked=true] span{background:#2877f6}
.addStops[aria-checked=true] span::before{transform:translateX(11px)}
.mapZoom{position:static;flex-direction:row;gap:6px;border:none;padding:0;background:none;box-shadow:none}
.mapZoom :deep(button){padding:0;font-size:17px}
#patrolCloudTools,#patrolCloudTools :deep(.cloudViews){display:contents}
.viewport{container-type:size;position:relative;overflow:hidden;min-width:0;min-height:0;background:var(--view-bg)}
canvas{position:absolute;inset:0;width:100%;height:100%;touch-action:none;cursor:crosshair}
canvas[data-tool=pan]{cursor:grab}
canvas[data-tool=pan]:active{cursor:grabbing}
.cursor{position:absolute;bottom:12px;left:12px;color:var(--view-muted);font:12px monospace;pointer-events:none}
</style>
