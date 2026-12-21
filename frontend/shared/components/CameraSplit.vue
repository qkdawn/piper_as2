<script setup>
import {ref} from 'vue'
defineProps({split:Boolean})
const defaultRatio=50
const ratio=ref(defaultRatio)
const resize=value=>{ratio.value=Math.max(20,Math.min(75,Math.round(value)))}
function drag(event){
  const handle=event.currentTarget
  if(!handle.hasPointerCapture(event.pointerId))return
  const box=handle.parentElement.getBoundingClientRect()
  resize(100*(event.clientY-box.top-handle.offsetHeight/2)/(box.height-handle.offsetHeight))
}
</script>

<template>
  <div class="cameraSplit" :class="{split}" :style="{'--camera':ratio+'fr','--lower':(100-ratio)+'fr'}">
    <slot name="camera"/>
    <div v-if="split" class="divider" role="separator" tabindex="0" aria-orientation="horizontal"
         aria-label="前置相机高度" aria-valuemin="20" aria-valuemax="75" :aria-valuenow="ratio"
         title="拖动调整高度，双击复位" @dblclick="resize(defaultRatio)"
         @keydown.up.prevent="resize(ratio-5)" @keydown.down.prevent="resize(ratio+5)"
         @pointerdown="$event.button===0&&$event.currentTarget.setPointerCapture($event.pointerId)" @pointermove="drag"/>
    <slot/>
  </div>
</template>

<style scoped>
.cameraSplit{display:grid;grid-template:minmax(0,1fr) / minmax(0,1fr);min-height:0;min-width:0;overflow:hidden}
.cameraSplit.split{grid-template-rows:minmax(0,var(--camera)) 10px minmax(0,var(--lower))}
.divider{display:grid;place-items:center;background:#222934;cursor:row-resize;touch-action:none;user-select:none}
.divider::before{content:"";width:44px;height:4px;border-radius:4px;background:#667589}
.divider:is(:hover,:focus-visible,:active)::before{background:#78bcff}
</style>
