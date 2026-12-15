<script setup>
import {shallowReactive,useTemplateRef,watch} from 'vue'
import {lidar} from '../renderers/scene.js'

// AS2 registered previews and the final FAST-LIO PCD share camera_init.
// The frame's cell size only determines whether to paint boxes or points.
const props=defineProps({frame:Object,externalReset:Boolean})
const host=useTemplateRef('host')
const view=shallowReactive({min:0,max:0,cut:null,roof:false,inside:false,blocked:false})
let scene
function syncView(){
  view.min=Math.floor(scene.bounds.min.z*10)/10
  view.max=Math.ceil(scene.bounds.max.z*10)/10
  view.cut=scene.cutZ
  view.roof=scene.autoCut!==null
  view.inside=scene.interior
}
function cut(z){
  scene.cut(typeof z==='number'&&z>=view.max?null:z)
  syncView()
}
function changeView(inside){
  if(!scene)return
  view.blocked=false
  if(inside)view.blocked=!scene.inside()
  else scene.reset()
  syncView()
}
watch(host,(element,_,cleanup)=>{
  if(!element)return
  scene=lidar(element,{cumulative:true})
  const stop=watch(()=>props.frame,frame=>{
    if(!frame)return
    scene.paint(frame)
    syncView()
  },{immediate:true})
  cleanup(()=>{stop();scene.dispose();scene=null;view.blocked=false})
},{flush:'post'})
defineExpose({zoom:factor=>scene?.zoom(factor),reset:()=>changeView(false)})
</script>

<template>
<div v-if="frame" class="taskCloud" ref="host"></div>
<div class="cloudBar">
  <slot/>
  <div v-if="frame" class="cloudViews">
    <button v-if="frame.cameraInit||frame.step" :title="view.inside?'返回地图全景':'从空旷处观察，拖动环视，滚轮缩放'" @click="changeView(!view.inside)">{{ view.inside?'外部视角':'内部视角' }}</button>
    <button v-if="!externalReset" title="恢复默认取景和自动去顶" @click="changeView(false)">重置视角</button>
  </div>
  <span v-if="view.blocked" class="cloudNotice" role="status">暂未找到足够的内部空间，已保留当前视角</span>
</div>
<div v-if="frame&&view.max-view.min>.2" class="cloudCut">
  <button v-if="view.roof" :title="view.cut===null?'根据地图高度隐藏顶层':'取消剖切，显示包括顶层在内的全部点云'" @click="cut(view.cut===null?'auto':null)">{{ view.cut===null?'自动去顶':'显示全部' }}</button>
  <span v-else>高度剖切</span>
  <input type="range" aria-label="高度剖切" title="相对建图原点的剖切高度" :min="view.min" :max="view.max" step="0.1" :value="view.cut??view.max" @input="cut($event.target.valueAsNumber)">
  <output>{{ view.cut===null?'全部':view.cut.toFixed(1)+' m' }}</output>
</div>
</template>

<style scoped>
.cloudBar{flex-wrap:wrap;color:white}
.cloudViews{display:flex;margin-left:auto;gap:8px}
.cloudNotice{width:100%;text-align:right}
.cloudCut{position:absolute;bottom:14px;right:16px;display:flex;align-items:center;gap:10px;color:white;
  padding:6px 12px;background:#13253ceb;border-radius:10px;font-size:13px;font-variant-numeric:tabular-nums}
.cloudCut button{background:transparent;border:0;color:#8de3ff;padding:2px 0;font-size:inherit}
.cloudCut button:hover{text-decoration:underline}
.cloudCut input{width:clamp(85px,10vw,185px);accent-color:#53cdef;cursor:pointer}
.cloudCut output{min-width:4.2em;text-align:right}
#mapCloud .cloudCut{right:auto;left:18px;bottom:18px}
</style>
