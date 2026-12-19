<script setup>
import {ref,watchEffect,computed} from 'vue'

const props=defineProps(['grid','route','pose','path','locked'])
const emit=defineEmits(['pick','select'])
const canvas=ref(null),zoom=ref(1),offset=ref([0,0])
const markers=computed(()=>props.route.map(point=>{
  const [x,y]=props.grid.toCanvas(point)
  return {left:x/props.grid.width*100+'%',top:y/props.grid.height*100+'%'}
}))
watchEffect(()=>{
  const c=canvas.value,g=props.grid
  if(!c)return
  const ctx=c.getContext('2d')
  ctx.drawImage(g.tile,0,0)
  if(props.path.length){
    ctx.strokeStyle='#168ace'
    ctx.lineWidth=2
    ctx.beginPath()
    props.path.forEach((p,i)=>{
      const [x,y]=g.toCanvas(p)
      i?ctx.lineTo(x,y):ctx.moveTo(x,y)
    })
    ctx.stroke()
  }
},{flush:'post'})
const robot=computed(()=>{
  const [x,y]=props.grid.toCanvas(props.pose)
  return {left:x/props.grid.width*100+'%',top:y/props.grid.height*100+'%',
    transform:'translate(-50%,-50%) rotate('+((props.grid.yaw||0)-props.pose[2])+'rad)'}
})
function scale(factor){
  const next=Math.max(1,Math.min(8,zoom.value*factor))
  offset.value=offset.value.map(v=>next===1?0:v*next/zoom.value)
  zoom.value=next
}
let start
function down(e){
  if(e.button!==0)return
  start={x:e.clientX,y:e.clientY,offset:offset.value,moved:false}
  canvas.value.setPointerCapture(e.pointerId)
}
function move(e){
  if(!start)return
  const dx=e.clientX-start.x,dy=e.clientY-start.y
  if(Math.hypot(dx,dy)>4)start.moved=true
  if(!start.moved||zoom.value===1)return
  offset.value=[dx,dy].map((d,i)=>{
    const limit=[canvas.value.offsetWidth,canvas.value.offsetHeight][i]*(zoom.value-1)/2
    return Math.min(limit,Math.max(-limit,start.offset[i]+d))
  })
}
function up(e){
  const click=start&&!start.moved
  start=null
  if(!click||props.locked)return
  const g=props.grid,b=canvas.value.getBoundingClientRect()
  const [x,y]=g.toMap((e.clientX-b.left)*g.width/b.width,(e.clientY-b.top)*g.height/b.height)
  emit('pick',+x.toFixed(3),+y.toFixed(3))
}
</script>

<template>
  <div class="viewport" @wheel.prevent="scale($event.deltaY<0?1.25:.8)">
    <div class="sheet" :style="{'--ratio':grid.width/grid.height,'--zoom':zoom,transform:'translate('+offset[0]+'px,'+offset[1]+'px)'}">
      <canvas ref="canvas" :width="grid.width" :height="grid.height" aria-label="点击地图添加巡检点"
        :style="{cursor:locked?'default':'crosshair'}" @pointerdown="down" @pointermove="move" @pointerup="up" @pointercancel="start=null"/>
      <button v-for="(style,i) in markers" :key="i" :style="style" class="marker" :disabled="locked" :aria-label="'编辑第'+(i+1)+'站'" @click="emit('select',i)">{{i+1}}</button>
      <svg v-if="pose" class="robot" :style="robot" viewBox="0 0 28 28"><path d="M3 3 25 14 3 25 8 14Z" stroke="white" stroke-width="2" fill="#df690d"/></svg>
    </div>
    <div class="zoom">
      <button aria-label="放大地图" title="放大地图" :disabled="zoom>=8" @click="scale(1.25)">+</button>
      <button aria-label="复位地图" title="复位地图" @click="scale(0)">{{Math.round(zoom*100)}}%</button>
      <button aria-label="缩小地图" title="缩小地图" :disabled="zoom<=1" @click="scale(.8)">−</button>
    </div>
  </div>
</template>

<style scoped>
.viewport{container-type:size;position:relative;display:grid;place-items:center;overflow:hidden;background:#e1e8f0}
.sheet{position:absolute;width:calc(min(100cqw,100cqh * var(--ratio)) * var(--zoom));aspect-ratio:var(--ratio)}
canvas{display:block;width:100%;height:100%;touch-action:none;image-rendering:pixelated}
.marker,.robot{position:absolute;pointer-events:none;filter:drop-shadow(0 2px 3px #102d5850)}
.marker:enabled:hover{background:#134494;outline:4px solid #407cf343}
.marker{pointer-events:auto;padding:0;display:grid;place-items:center;transform:translate(-50%,-50%);background:var(--brand);border:2px solid white;color:white;font:600 12px/1 system-ui;border-radius:50%;min-width:25px;height:25px}
.robot{width:30px}
.zoom{position:absolute;right:14px;bottom:14px;display:grid;background:white;box-shadow:0 2px 9px #24365423;border:1px solid #ccd6e3;border-radius:9px;overflow:hidden}
.zoom button{background:white;color:#223756;border:0;height:34px;width:44px;font-size:20px;padding:0}
.zoom button:nth-child(2){font-size:11px;border-block:1px solid var(--edge)}
.zoom button:enabled:hover{color:var(--brand);background:#edf4ff}
.zoom button:disabled{color:#99a9bc}
</style>
