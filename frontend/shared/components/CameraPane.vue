<script setup>
import {computed} from 'vue'
import {useVideo} from '../../communication/useVideo'

const props=defineProps({connected:Boolean})
const {visible,state,label,status,paused,toggle}=useVideo(computed(()=>props.connected))
</script>

<template>
  <div id="live-camera" class="cameraPane" aria-label="前置相机">
    <video autoplay muted playsinline id="camera-frame" ref="video" aria-label="机械狗前置相机画面"
      aria-describedby="camera-status" :hidden="!visible"></video>
    <svg v-if="!visible" class="cameraEmpty" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round">
      <rect x="2" y="5" width="14" height="14" rx="3"/><path d="m16 10 6-3v10l-6-3"/>
    </svg>
    <div class="viewHead">
      <span id="camera-status" class="viewLabel" role="status" :data-state="state">前置相机 · {{ status }}</span>
      <div class="viewTools">
        <button id="camera-toggle" type="button" :title="label" :aria-pressed="!paused" @click="toggle">
          {{ connected?'视频预览':'自动预览' }}<i aria-hidden="true"/>
        </button>
        <slot/>
      </div>
    </div>
  </div>
</template>

<style scoped>
#live-camera.cameraPane{position:relative;display:grid;place-items:center;min-width:0;min-height:0;overflow:hidden;container-type:inline-size;background:radial-gradient(ellipse at center,#141c26,#090d13 85%)}
video{position:absolute;width:100%;height:100%;object-fit:contain}
.cameraEmpty{color:#667a94;width:44px}
.cameraPane:has([data-state=stale]){outline:2px solid #d59224;outline-offset:-2px}
#camera-status[data-state=stale]{color:#ffd59b;background:#482e17}
#camera-status[data-state=online]::before{background:#42d89e}
#camera-toggle i{width:24px;height:14px;border-radius:8px;background:#525f70;padding:2px}
#camera-toggle i::before{content:"";display:block;width:10px;height:10px;background:white;border-radius:50%}
#camera-toggle[aria-pressed=true] i{background:#4383f5}
#camera-toggle[aria-pressed=true] i::before{transform:translateX(10px)}
@container (max-width:290px){
  .viewHead{display:grid;grid-template-columns:1fr auto;justify-items:start}
  .viewTools{display:contents}
  .viewTools :slotted(button){grid-area:1/2}
  #camera-toggle{grid-area:2/1}
}
</style>
