<script setup>
defineProps({inset:Boolean})
let drag
function begin(e){
  if(e.button!==0)return
  const handle=e.currentTarget,parent=handle.parentElement
  const target=handle.classList.contains('corner')?parent:parent.querySelector('[data-resize-panel]')||parent.querySelector('.navigationPanel')
  handle.setPointerCapture(e.pointerId)
  drag={parent,x:e.clientX,y:e.clientY,w:target.offsetWidth,h:target.offsetHeight}
}
function resize(e){
  if(!drag||!e.currentTarget.hasPointerCapture(e.pointerId))return
  const {parent,x,y,w,h}=drag
  if(e.currentTarget.classList.contains('corner')){
    parent.style.width=Math.max(176,w+x-e.clientX)+'px'
    parent.style.height=Math.max(130,h+y-e.clientY)+'px'
  }else parent.style.setProperty('--task-width',Math.max(306,Math.min(510,w+x-e.clientX))+'px')
}
function reset(e){
  const parent=e.currentTarget.parentElement
  for(const key of ['width','height','--task-width'])parent.style.removeProperty(key)
}
</script>

<template>
  <div class="grip" :class="{corner:inset}" :title="inset?'拖动调整副视图大小，双击复位':'拖动调整任务栏宽度，双击复位'"
       @pointerdown.stop="begin" @pointermove="resize" @lostpointercapture="drag=null" @dblclick="reset"/>
</template>

<style scoped>
.grip{position:absolute;z-index:5;top:0;bottom:0;right:var(--panel-size);transform:translateX(50%);width:9px;cursor:col-resize;touch-action:none;display:grid;place-items:center}
.grip:after{content:"";background:#a9b8cc;width:3px;height:34px;border-radius:3px}
.grip:hover:after,.grip:active:after{background:#3985eb}
.corner{left:0;bottom:auto;right:auto;transform:none;width:15px;height:15px;cursor:nwse-resize}
.corner:after{width:3px;height:13px;transform:rotate(45deg)}
@media(max-width:820px){.grip:not(.corner){display:none}}
</style>
