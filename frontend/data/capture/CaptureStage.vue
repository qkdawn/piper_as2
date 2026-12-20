<script setup>
import {computed,inject,ref} from 'vue'
import CameraSplit from '../../shared/components/CameraSplit.vue'
import {useVideo} from '../../communication/useVideo'
import {useDevice} from '../../communication/device'
import {SvgIcon} from '../../app/workspace'

const device=useDevice()
const standalone=inject('config').entry==='sensors'
const focus=ref(standalone?'cloud':'split')
function enlarge(pane){
  focus.value=focus.value==='split'?pane:'split'
}
const {visible,state,label,status,toggle}=useVideo(computed(()=>!standalone&&device.connected))
</script>

<template>
  <CameraSplit id="captureStage" :data-main="focus" :split="focus==='split'"
       @keydown.esc="!standalone&&(focus='split')">
    <template #camera>
      <div v-if="!standalone" v-show="focus!=='cloud'" class="captureCamera">
        <video autoplay muted playsinline id="camera-frame" ref="video" aria-label="机械狗前置相机画面" aria-describedby="camera-status" :hidden="!visible"></video>
        <div class="cameraEmpty" v-if="!visible"><SvgIcon name="cam" :size="36"/></div>
        <span id="camera-status" role="status" :data-state="state">前置相机 · {{ status }}</span>
        <button id="camera-toggle" @click="toggle">{{ label }}</button>
        <button class="enlarge" :title="focus==='camera'?'恢复上下布局':'放大前置相机'" @click="enlarge('camera')">
          <SvgIcon :name="focus==='camera'?'focus':'expand'"/>
        </button>
      </div>
    </template>
    <div v-show="focus!=='camera'" class="reconstruction">
      <slot/>
      <button v-if="!standalone" class="enlarge" :title="focus==='cloud'?'恢复上下布局':'放大建图'" @click="enlarge('cloud')">
        <SvgIcon :name="focus==='cloud'?'focus':'expand'"/>
      </button>
    </div>
  </CameraSplit>
</template>

<style scoped>
#captureStage{position:relative;background:#101d2f}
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
</style>
