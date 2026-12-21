<script setup>
import {computed,ref,watch} from 'vue'

const props=defineProps(['markers','route','selected','editable','projectBack','contains','removable'])
const emit=defineEmits(['select','edit','remove','swap'])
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
  const dx=b.x-a.x,dy=b.y-a.y
  return [{a,b,length:Math.hypot(dx,dy),angle:Math.atan2(dy,dx)*180/Math.PI}]
}))
function begin(e,index,turn=false){
  if(e.button!==0||!props.editable||gesture.value)return
  const {x,y}=points.value[index]
  e.currentTarget.setPointerCapture(e.pointerId)
  gesture.value={id:e.pointerId,index,turn,x,y,startX:e.clientX,startY:e.clientY}
  emit('select',index)
}
function move(e){
  const g=gesture.value
  if(!g||g.id!==e.pointerId)return
  const dx=e.clientX-g.startX,dy=e.clientY-g.startY
  if(!g.position&&g.angle==null&&Math.hypot(dx,dy)<3)return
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
  if(g.angle!=null)emit('edit',g.index,{yaw:g.angle})
  if(g.position){
    const [x,y]=props.projectBack(g.position)
    emit('edit',g.index,{x:+x.toFixed(3),y:+y.toFixed(3)})
  }
}
watch(()=>props.editable,()=>{gesture.value=null})
function heading(delta){
  emit('edit',props.selected,{yaw:((current.value.yaw??90)+delta+540)%360-180})
}
</script>

<template>
  <div ref="layer" class="overlay" :class="{editable}" @pointermove="move" @pointerup="finish"
       @pointercancel="gesture=null" @lostpointercapture="gesture=null" @keydown.esc="gesture=null">
    <svg class="links" aria-hidden="true">
      <g v-for="({a,b,length,angle},i) in segments" :key="i">
        <line :x1="a.x" :y1="a.y" :x2="b.x" :y2="b.y"/>
        <path v-if="length>40" :transform="'translate('+((a.x+b.x)/2)+' '+((a.y+b.y)/2)+') rotate('+angle+')'" d="M-6 -6 7 0 -6 6 -3 0Z"/>
      </g>
    </svg>
    <template v-for="(p,i) in points" :key="i">
      <div v-if="p" class="anchor" :class="{chosen:i===selected&&editable,invalid:gesture?.index===i&&gesture.invalid}"
           :style="{left:p.x+'px',top:p.y+'px'}">
        <div v-if="p.yaw!=null||i===selected&&editable" class="bearing"
             :class="{free:p.yaw==null}" :style="{transform:'rotate('+(-(p.yaw??90))+'deg)'}">
          <button v-if="i===selected&&editable" class="handle" :aria-label="'第'+(i+1)+'站的朝向手柄'"
                  title="拖动设置朝向，方向键微调" @pointerdown="begin($event,i,true)"
                  @keydown.left.prevent="heading(5)" @keydown.right.prevent="heading(-5)">
            <svg viewBox="0 0 24 24"><path d="M5 5 20 12 5 19 8 12Z"/></svg>
          </button>
        </div>
        <button class="pin" :disabled="!editable" :aria-label="'编辑第'+(i+1)+'站'" :aria-pressed="i===selected"
                @pointerdown="begin($event,i)" @click="emit('select',i)">{{i+1}}</button>
      </div>
    </template>
    <div class="legend" title="虚线表示访问顺序，实际行走路径由机载规划" v-if="segments.length"><i/>访问顺序</div>
    <div v-if="editable&&current" class="tools" :class="{above:current.y>layer?.clientHeight/2}">
      <strong>第 {{selected+1}} 站</strong>
      <span :class="{invalid:gesture?.invalid}">{{gesture?.invalid?'超出地图':current.yaw==null?'拖箭头定朝向':current.yaw+'°'}}</span>
      <button v-if="current.yaw!=null" @click="emit('edit',selected,{yaw:null})">自由朝向</button>
      <template v-if="route.length>1">
        <button aria-label="提前访问" title="提前访问" :disabled="selected===0" @click="emit('swap',selected,selected-1)">前移</button>
        <button aria-label="延后访问" title="延后访问" :disabled="selected===route.length-1" @click="emit('swap',selected,selected+1)">后移</button>
      </template>
      <button v-if="removable!==false" class="remove" @click="emit('remove',selected)">删除</button>
    </div>
  </div>
</template>

<style scoped>
.overlay,.links{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.links line{stroke:#ffd685;stroke-width:2.3;stroke-dasharray:6 5;stroke-linecap:round}
.links path{fill:#ffdc90;stroke:#122239;stroke-width:1.2}
.anchor{position:absolute;--tone:#ffda91}
.anchor.chosen{z-index:1;--tone:#6ae3e0}
.anchor.invalid{--tone:#ff8484}
.pin,.handle{position:absolute;transform:translate(-50%,-50%);border-radius:50%;padding:0;background:var(--tone);color:#102039;border:2px solid #13243c;box-shadow:0 1px 5px #08192988;width:23px;height:23px;font:700 12px system-ui;touch-action:none}
.editable button{pointer-events:auto}
.pin:enabled{cursor:grab}
.pin:active{cursor:grabbing}
.chosen .pin,.pin:hover{outline:2px solid var(--tone);outline-offset:2px}
.bearing{position:absolute;transform-origin:0 50%;width:26px;height:3px;top:-1.5px;background:var(--tone)}
.bearing:after{content:"";position:absolute;right:-4px;top:-3px;border:5px solid transparent;border-left:7px solid var(--tone)}
.chosen .bearing{width:36px}
.chosen .bearing:after{display:none}
.bearing.free{background:repeating-linear-gradient(90deg,var(--tone) 0 4px,transparent 4px 7px)}
.handle{left:100%;top:50%;cursor:crosshair;display:grid;place-items:center}
.handle svg{width:16px;fill:currentColor}
.tools,.legend{position:absolute;display:flex;align-items:center;gap:6px;border-radius:9px;font-size:12px;white-space:nowrap}
.legend{bottom:32px;left:12px;background:#102238df;color:#f5deae;padding:6px 9px}
.legend i{width:23px;border-top:2px dashed #ffda91}
.tools{z-index:2;pointer-events:auto;width:max-content;max-width:calc(100% - 128px);flex-wrap:wrap;justify-content:center;bottom:42px;left:50%;transform:translateX(-50%);background:var(--panel,#fff);color:var(--ink);border:1px solid var(--edge);padding:6px 8px 6px 12px;box-shadow:0 4px 16px #03142650}
.tools.above{top:60px;bottom:auto}
.tools strong{font-size:13px;font-weight:600}
.tools span{color:var(--muted);margin-right:4px}
.tools .invalid{color:var(--danger)}
.tools button{border:0;background:var(--tint);color:var(--accent,var(--brand));padding:5px 8px;border-radius:5px;font:inherit}
.tools button:disabled{opacity:.45}
.tools .remove{color:var(--danger);background:color-mix(in srgb,currentColor 11%,transparent)}
.tools button:enabled:hover{background:color-mix(in srgb,currentColor 20%,transparent)}
</style>
