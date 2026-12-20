<script setup>
import {computed,inject,ref} from 'vue'
import {useVideo} from '../../communication/useVideo'
import {useDevice} from '../../communication/device'
import {SvgIcon} from '../../app/workspace'

const device=useDevice()
const standalone=inject('config').entry==='sensors'
const focus=ref(standalone?'cloud':'split')
const defaultRatio=50
const ratio=ref(defaultRatio)
const resize=value=>{ratio.value=Math.max(20,Math.min(75,Math.round(value)))}
function drag(event){
  const handle=event.currentTarget
  if(!handle.hasPointerCapture(event.pointerId))return
  const box=handle.parentElement.getBoundingClientRect()
  resize(100*(event.clientY-box.top-handle.offsetHeight/2)/(box.height-handle.offsetHeight))
}
function enlarge(pane){
  focus.value=focus.value==='split'?pane:'split'
}
const {visible,state,label,status,toggle}=useVideo(computed(()=>!standalone&&device.connected))
</script>

<template>
  <div id="captureStage" :data-main="focus" :style="{'--camera':ratio+'fr','--map':(100-ratio)+'fr'}"
       @keydown.esc="!standalone&&(focus='split')">
    <div v-if="!standalone" v-show="focus!=='cloud'" class="captureCamera">
      <video autoplay muted playsinline id="camera-frame" ref="video" aria-label="机械狗前置相机画面" aria-describedby="camera-status" :hidden="!visible"></video>
      <div class="cameraEmpty" v-if="!visible"><SvgIcon name="cam" :size="36"/></div>
      <span id="camera-status" role="status" :data-state="state">前置相机 · {{ status }}</span>
      <button id="camera-toggle" @click="toggle">{{ label }}</button>
      <button class="enlarge" :title="focus==='camera'?'恢复上下布局':'放大前置相机'" @click="enlarge('camera')">
        <SvgIcon :name="focus==='camera'?'focus':'expand'"/>
      </button>
    </div>
    <div v-if="focus==='split'" class="divider" role="separator" tabindex="0" aria-orientation="horizontal"
         aria-label="前置相机高度" aria-valuemin="20" aria-valuemax="75" :aria-valuenow="ratio"
         title="拖动调整高度，双击复位" @dblclick="resize(defaultRatio)"
         @keydown.up.prevent="resize(ratio-5)" @keydown.down.prevent="resize(ratio+5)"
         @pointerdown="$event.button===0&&$event.currentTarget.setPointerCapture($event.pointerId)" @pointermove="drag"/>
    <div v-show="focus!=='camera'" class="reconstruction">
      <slot/>
      <button v-if="!standalone" class="enlarge" :title="focus==='cloud'?'恢复上下布局':'放大建图'" @click="enlarge('cloud')">
        <SvgIcon :name="focus==='cloud'?'focus':'expand'"/>
      </button>
    </div>
  </div>
</template>

<style scoped>
#captureStage{display:grid;grid-template: minmax(0,1fr) / minmax(0,1fr);position:relative;overflow:hidden;background:#101d2f}
#captureStage[data-main=split]{grid-template-rows:minmax(0,var(--camera)) 10px minmax(0,var(--map))}
.captureCamera,.reconstruction{position:relative;min-height:0;overflow:hidden}
.reconstruction{container-type:size}
.captureCamera{background:#0b1729;color:white}
.captureCamera video,.cameraEmpty{width:100%;height:100%;object-fit:contain}
.cameraEmpty{display:grid;place-items:center;color:#7e97b9}
#camera-status,#camera-toggle,.enlarge{position:absolute;top:14px}
#camera-status{left:16px;padding:6px 9px;border-radius:7px;background:#13253ceb;color:white;font-size:13px}
#camera-status[data-state=stale]{background:#9b4512}
#camera-status[data-state=online]::before{display:inline-block;background:#49e1ae}
#camera-toggle{right:58px}
#captureStage .enlarge{right:16px;width:32px;height:32px;padding:0;display:grid;place-items:center;
  border:1px solid #ffffff30;border-radius:8px;background:#13253ceb;color:white;cursor:pointer}
#captureStage .enlarge:hover{background:#274667}
.reconstruction:has(.enlarge) :deep(.cloudBar){right:58px}
.divider{display:grid;place-items:center;background:#192d45;cursor:row-resize;touch-action:none;user-select:none}
.divider::before{content:"";width:44px;height:4px;border-radius:4px;background:#8195ab}
.divider:is(:hover,:focus-visible,:active)::before{background:#78bcff}
</style>
