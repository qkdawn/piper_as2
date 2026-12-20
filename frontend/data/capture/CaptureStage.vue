<script setup>
import {computed,inject,ref} from 'vue'
import {useVideo} from '../../communication/useVideo'
import {useDevice} from '../../communication/device'
import {SvgIcon} from '../../app/workspace'

const device=useDevice()
const standalone=inject('config').entry==='sensors'
const cameraMain=ref(false)
const {visible,state,label,status,toggle}=useVideo(computed(()=>!standalone&&device.connected))
</script>

<template>
  <div id="captureStage" :data-main="cameraMain?'camera':'cloud'">
  <div class="reconstruction" :class="{captureInset:cameraMain}">
    <slot/>
    <button v-if="cameraMain" class="captureSwap" aria-label="将采集点云切换为主视图" title="将采集点云切换为主视图" @click="cameraMain=false"><SvgIcon name="expand"/></button>
  </div>
  <div v-if="!standalone" class="captureCamera" :class="{captureInset:!cameraMain}">
    <video autoplay muted playsinline id="camera-frame" ref="video" aria-label="机械狗前置相机画面" aria-describedby="camera-status" :hidden="!visible"></video>
    <div class="cameraEmpty" v-if="!visible"><SvgIcon name="cam" :size="36"/></div>
    <span id="camera-status" role="status" :data-state="state">前置相机 · {{ status }}</span>
    <button v-if="cameraMain" id="camera-toggle" @click="toggle">{{ label }}</button>
    <button v-else class="captureSwap" aria-label="将前置相机切换为主视图" title="将前置相机切换为主视图" @click="cameraMain=true"><SvgIcon name="expand"/></button>
  </div>
  </div>
</template>

<style scoped>
#captureStage{position:relative;overflow:hidden;background:#101d2f;container-type:inline-size}
#captureStage>div{position:absolute;inset:0}
#captureStage>.captureInset{inset:auto 16px 70px auto;z-index:1;width:clamp(198px,30cqw,340px);
  aspect-ratio:16/9;border:1px solid #ffffff50;border-radius:12px;box-shadow:0 6px 24px #07122266;overflow:hidden}
.captureCamera{background:#0b1729;color:white}
.captureCamera video,.cameraEmpty{width:100%;height:100%;object-fit:contain}
.cameraEmpty{display:grid;place-items:center;color:#7e97b9}
#camera-status,#camera-toggle{position:absolute;top:14px;right:16px}
#camera-status{right:auto;left:16px;padding:6px 9px;border-radius:7px;background:#13253ceb;color:white;font-size:13px}
#camera-status[data-state=stale]{background:#9b4512}
#camera-status[data-state=online]::before{display:inline-block;background:#49e1ae}
#captureStage .captureSwap{position:absolute;inset:0;display:flex;align-items:start;justify-content:end;
  padding:11px;color:white;background:transparent;border:none;cursor:pointer}
#captureStage .captureSwap:hover{box-shadow:inset 0 0 0 2px #70b8ff;border-radius:11px}
#captureStage .captureSwap:focus-visible{outline:3px solid #70b8ff;outline-offset:-4px}
.captureInset #camera-status,.captureInset :deep(.cloudBar){left:10px;top:9px;font-size:12px;padding:2px 4px}
.captureInset :deep(.cloudBar),.captureInset :deep(.cloudCut),.captureInset :deep(.cloudHeights){display:none}
#camera-toggle{color:#1e3d62}
</style>
