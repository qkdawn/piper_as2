<script setup>
import {RotateCw} from '@lucide/vue'
import {computed,ref,watch} from 'vue'
import {useEventListener} from '@vueuse/core'

const props=defineProps(['catalog','hideLinks','markers','route','selected','editable','projectBack','contains'])
const emit=defineEmits(['select','edit'])
const layer=ref(null),gesture=ref(null)
const points=computed(()=>props.markers.map((xy,i)=>{
  if(!xy||!props.route[i])return null
  const preview=gesture.value?.index===i?gesture.value:null
  const [x,y]=preview?.position||xy
  return {x,y,yaw:preview?.angle??props.route[i][2]}
}))
const current=computed(()=>points.value[props.selected])
const segments=computed(()=>points.value.flatMap((b,i)=>{
  const a=points.value[i-1]
  if(!a||!b)return []
  return [{a,b}]
}))
const turning=ref(false)
function orient(){
  turning.value=true
}
defineExpose({orient})
function cancel(){
  gesture.value=null
  turning.value=false
}
useEventListener(window,'keydown',e=>{if(e.key==='Escape')cancel()})
watch([()=>props.editable,()=>props.route.length],cancel)
watch(()=>props.selected,i=>{if(gesture.value?.index!==i)cancel()})
function begin(e,index,turn=false){
  if(props.catalog)return
  if(e.button!==0||!props.editable||gesture.value||!points.value[index])return
  const {x,y}=points.value[index]
  e.currentTarget.setPointerCapture(e.pointerId)
  gesture.value={id:e.pointerId,index,turn,x,y,startX:e.clientX,startY:e.clientY}
  emit('select',index)
}
function move(e){
  const g=gesture.value
  if(!g||g.id!==e.pointerId)return
  const dx=e.clientX-g.startX,dy=e.clientY-g.startY
  if(!g.turn&&!g.position&&g.angle==null&&Math.hypot(dx,dy)<3)return
  if(g.turn){
    const rect=layer.value.getBoundingClientRect()
    const x=e.clientX-rect.left-g.x,y=g.y-e.clientY+rect.top
    if(Math.hypot(x,y)>5)g.angle=Math.round(Math.atan2(y,x)*180/Math.PI)
  }else{
    g.position=[g.x+dx,g.y+dy]
    g.invalid=!props.contains(props.projectBack(g.position))
  }
}
function finish(e){
  const g=gesture.value
  if(!g||g.id!==e.pointerId)return
  move(e)
  gesture.value=null
  if(!props.editable||g.invalid)return
  if(g.turn)turning.value=false
  if(g.angle!=null)emit('edit',g.index,{yaw:g.angle})
  if(g.position){
    const [x,y]=props.projectBack(g.position)
    emit('edit',g.index,{x:+x.toFixed(3),y:+y.toFixed(3)})
  }
}
</script>

<template>
  <div ref="layer" class="overlay" :class="{turning:turning&&current}" @pointermove="move" @pointerup="finish"
       @pointercancel="cancel" @lostpointercapture="gesture=null" @pointerdown.self="begin($event,selected,true)">
    <svg v-if="!hideLinks" class="links" aria-hidden="true">
      <line v-for="({a,b},i) in segments" :key="i" :x1="a.x" :y1="a.y" :x2="b.x" :y2="b.y"/>
    </svg>
    <template v-for="(p,i) in points" :key="i">
      <button v-if="p" class="pin" :class="{chosen:i===selected,invalid:gesture?.index===i&&gesture.invalid}"
              :style="{left:p.x+'px',top:p.y+'px'}" :disabled="!editable" :aria-label="'地图第'+(i+1)+'站'"
              :aria-pressed="i===selected" @pointerdown="begin($event,i)" @click="emit('select',i)">
        {{i+1}}
        <svg v-if="p.yaw!=null" viewBox="-14 -14 28 28" :style="{transform:'rotate('+(-p.yaw)+'deg)'}" aria-hidden="true">
          <path d="M8.8 -3.3 10.65 -1.25Q11.85 0 10.65 1.25L8.8 3.3"/>
        </svg>
      </button>
    </template>
    <button v-if="editable&&current" class="orient" :aria-pressed="turning"
            :style="{left:current.x+'px',top:current.y+'px'}"
            :aria-label="turning?'取消定向':'调整朝向'" :title="turning?'取消定向':'调整朝向'" @click="turning=!turning">
      <RotateCw :size="16"/>
    </button>
  </div>
</template>

<style scoped>
.overlay,.links{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.links line{stroke:#79b4ff;stroke-width:2;stroke-dasharray:6 6;stroke-linecap:round}
.overlay .pin{position:absolute;transform:translate(-50%,-50%);width:30px;height:30px;min-height:0;box-sizing:border-box;
  display:grid;place-items:center;padding:0;border:2px solid #4588ed;border-radius:50%;background:#f4f8ff;
  color:#144aa2;font:600 12px/1 system-ui;opacity:1;touch-action:none}
.pin:enabled{pointer-events:auto;cursor:grab}
.pin:active{cursor:grabbing}
.pin svg{position:absolute;inset:-1px;width:28px;height:28px;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;pointer-events:none}
.overlay .pin.chosen{z-index:1;background:#2267f2;color:white;border-color:white;box-shadow:0 0 0 4px #4092ff65}
.overlay .pin.invalid{background:#c94444}
.overlay.turning{pointer-events:auto;cursor:crosshair;touch-action:none}
.turning .pin{pointer-events:none}
.overlay .orient{position:absolute;transform:translate(14px,-40px);pointer-events:auto;display:grid;place-items:center;
  background:var(--view-tool);color:var(--view-ink);width:28px;height:28px;padding:0;border:1px solid var(--view-edge);border-radius:50%;cursor:pointer}
.overlay .orient:hover{background:var(--view-hover)}
.overlay .orient[aria-pressed=true]{background:#2267f2;color:white}
</style>
