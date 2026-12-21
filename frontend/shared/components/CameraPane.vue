<script setup>
import {computed} from 'vue'
import {useVideo} from '../../communication/useVideo'

const props=defineProps({connected:Boolean,bare:Boolean})
const {visible,state,status}=useVideo(computed(()=>props.connected))
</script>

<template>
  <div id="live-camera" class="cameraPane" aria-label="前置相机">
    <video autoplay muted playsinline id="camera-frame" ref="video" aria-label="机械狗前置相机画面"
      aria-describedby="camera-status" :hidden="!visible"></video>
    <svg v-if="!visible" class="cameraEmpty" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round">
      <rect x="2" y="5" width="14" height="14" rx="3"/><path d="m16 10 6-3v10l-6-3"/>
    </svg>
    <span v-if="bare" id="camera-status" role="status" class="videoState" :data-state="state">{{status}}</span>
    <div v-else class="viewHead">
      <span id="camera-status" class="viewCaption" role="status" :data-state="state" :class="{overVideo:visible}">前置相机<span v-if="state==='stale'">{{ status }}</span></span>
      <div class="viewTools">
        <slot/>
      </div>
    </div>
  </div>
</template>

<style scoped>
#live-camera.cameraPane{position:relative;display:grid;place-items:center;min-width:0;min-height:0;overflow:hidden;container-type:inline-size}
video{position:absolute;width:100%;height:100%;object-fit:contain}
.cameraEmpty{color:#667a94;width:44px}
.videoState{position:absolute;bottom:12px;left:12px;background:#0b1526bd;border-radius:6px;padding:4px 8px;font-size:12px;pointer-events:none}
.videoState:not([data-state=stale]){width:1px;height:1px;padding:0;overflow:hidden;clip-path:inset(50%)}
.cameraPane:has([data-state=stale]){outline:2px solid #d59224;outline-offset:-2px}
#camera-status{color:var(--view-ink)}
#camera-status.overVideo{color:#f0f5fc;background:#0b1526bd;backdrop-filter:blur(8px)}
#camera-status[data-state=stale]{color:#fff1dd;--caption-detail:#ffd59b;background:#482e17}
#camera-status[data-state=online]::before{background:#42d89e}
</style>
