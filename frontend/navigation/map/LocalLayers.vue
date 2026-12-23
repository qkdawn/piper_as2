<script setup>
import Button from '../../shared/ui/Button.vue'
import {computed,reactive,shallowRef,watch,onBeforeUnmount,ref} from 'vue'

const props=defineProps(['state','planner'])
const emit=defineEmits(['update'])
const layers=[
 ['plan','全局路径','#70a6ff'],['prediction','局部轨迹','#43ec9d'],
 ['hits','局部障碍','#ff4755'],['inflation','地形与膨胀区','#ffab43'],['unknown','未知','#a7a2cd']
]
const open=ref(false)
const show=reactive(Object.fromEntries(layers.map(([key])=>[key,true])))
const raster=shallowRef(null),elapsed=ref(0)
let received=performance.now()
const clock=setInterval(()=>{elapsed.value=(performance.now()-received)/1000},200)
onBeforeUnmount(()=>clearInterval(clock))
watch(()=>props.state,()=>{received=performance.now();elapsed.value=0})
const view=computed(()=>props.state?.connected&&props.state?.pose?props.state.localView:null)
const age=item=>(item?.ageAtRead??(item?.age+props.state?.age))+elapsed.value
const fresh=item=>item&&age(item)>=0&&age(item)<2
const grid=computed(()=>fresh(view.value?.grid)?view.value.grid:null)
const cloud=computed(()=>fresh(view.value?.cloud)?view.value.cloud:null)
const occupied=computed(()=>fresh(view.value?.occupied)?view.value.occupied.data:null)
const cylinders=computed(()=>fresh(view.value?.cylinders)?view.value.cylinders:null)
const inflated=computed(()=>fresh(view.value?.inflated)?view.value.inflated.data:null)
const attempts=computed(previous=>{
 const list=view.value?.attempts
 if(!Array.isArray(list)||!['running','returning'].includes(props.state?.phase))return null
 const valid=list.filter(fresh)
 return previous?.length===valid.length&&valid.every((item,i)=>item===previous[i])?previous:valid
})
const fan=computed(()=>['running','returning'].includes(props.state?.phase)&&fresh(view.value?.fan)?view.value.fan.data:null)
const prediction=computed(()=>{
 const t=view.value?.trajectory
 return ['running','returning'].includes(props.state?.phase)&&fresh(t)&&Array.isArray(t.points)&&
   t.points.every(p=>Array.isArray(p)&&p.length===2&&p.every(Number.isFinite))?t.points:null
})
watch(grid,async (g,_,cleanup)=>{
 let cancelled=false
 cleanup(()=>{cancelled=true})
 if(!g){raster.value=null;return}
 const {mapId,epoch}=props.state
 const sampled=received-1000*(g.age+props.state.age)
 try{
  const {w,h,origin,yaw,res,cells}=g
  if(![w,h].every(n=>Number.isInteger(n)&&n>0&&n<=512)||!(res>0)||
    origin.length!==2||![...origin,res,yaw].every(Number.isFinite)||typeof cells!=='string')throw Error()
  const packed=Uint8Array.from(atob(cells),c=>c.charCodeAt(0))
  const reader=new Blob([packed]).stream().pipeThrough(new DecompressionStream('deflate')).getReader()
  const data=new Uint8Array(w*h)
  let offset=0
  for(;;){
   const {value,done}=await reader.read()
   if(done)break
   if(cancelled||offset+value.length>data.length){await reader.cancel();throw Error()}
   data.set(value,offset);offset+=value.length
  }
  if(offset!==data.length||data.some(v=>v>4))throw Error()
  if(!cancelled)raster.value={g,data,mapId,epoch,sampled,
   unknown:Math.round(100*data.reduce((n,v)=>n+(v===4),0)/data.length),
   obstacles:data.reduce((n,v)=>n+(v===3),0)}
 }catch{if(!cancelled)raster.value=null}
},{immediate:true})
// Keep the last complete frame during decode, with its own expiry and map binding.
const displayed=computed(()=>{
 const r=raster.value
 if(!grid.value||!r||r.mapId!==props.state.mapId||r.epoch!==props.state.epoch)return null
 return received+1000*elapsed.value-r.sampled<2000?r:null
})
const tile=computed(()=>{
 if(!displayed.value)return null
 const {g,data}=displayed.value
 const canvas=document.createElement('canvas')
 canvas.width=g.w;canvas.height=g.h
 const ctx=canvas.getContext('2d'),image=ctx.createImageData(g.w,g.h)
 const colors=[null,show.inflation&&[255,171,67,70],show.inflation&&[255,144,38,132],
  show.hits&&[255,71,85,255],show.unknown&&[167,162,205,55]]
 // ROS row zero is at the lower edge of the map.
 for(let y=0;y<g.h;y++)for(let x=0;x<g.w;x++){
  const color=colors[data[y*g.w+x]]
  if(color)image.data.set(color,4*((g.h-1-y)*g.w+x))
 }
 ctx.putImageData(image,0,0)
 return {...g,tile:canvas,hits:show.hits?data:null}
})
watch(()=>[show.plan,show.prediction,prediction.value,tile.value,cloud.value,fan.value,occupied.value,inflated.value,attempts.value,cylinders.value],()=>{
 emit('update',{plan:show.plan,trajectory:show.prediction?prediction.value:null,grid:tile.value,cloud:cloud.value,
  heights:prediction.value?view.value.trajectory.heights:null,
  cylinders:cylinders.value,
  occupied:occupied.value,inflated:inflated.value,attempts:attempts.value,fan:show.prediction?fan.value:null})
},{immediate:true})
const gridStats=computed(()=>{
 if(!displayed.value)return ''
 const {obstacles,unknown}=displayed.value
 return '障碍 '+obstacles+' 格 · 未知 '+unknown+'%'
})
const status=computed(()=>{
 if(!props.state?.connected)return '未连接'
 if(!props.state?.pose)return '等待定位'
 if(!view.value)return '暂无局部数据'
 if(!grid.value)return view.value.grid?'局部图已过期':'等待局部图'
 if(!tile.value)return '读取局部图中'
 return '局部图 '+((received-displayed.value.sampled)/1000+elapsed.value).toFixed(1)+' 秒前'
})
</script>

<template>
 <div class="layers" role="group" aria-label="导航图层" @keydown.esc.stop="open=false">
  <Button variant="ghost" size="xs" class="legend-toggle" type="button" :aria-expanded="open" @click="open=!open">图层 {{open?'▾':'▴'}}</Button>
  <div class="legend-items" :class="{open}">
  <Button variant="ghost" size="xs" v-for="([key,label,color],i) in layers" :key="key" type="button" :aria-pressed="show[key]"
    @click="show[key]=!show[key]"><i :class="{line:i<2}" :style="{background:color}"/>{{key==='prediction'&&planner?planner+' 轨迹':label}}</Button>
  </div>
  <small v-if="state?.connected&&state.pose" :title="gridStats">
    {{status}}<template v-if="!prediction&&state.phase==='running'"> · 等待轨迹</template>
  </small>
 </div>
</template>

<style scoped>
.layers{position:absolute;bottom:34px;left:12px;max-width:calc(100% - 24px);max-height:calc(100% - 94px);overflow:auto;background:var(--view-tool);color:var(--view-ink);border:1px solid var(--view-edge);border-radius:7px;padding:2px}
.legend-items{display:flex;align-items:center;flex-wrap:wrap}
.layers .legend-toggle{display:none}
@container (max-width:490px) or (max-height:240px){
 .layers .legend-toggle{display:inline-flex}
 .legend-items:not(.open){display:none}
 .legend-items.open{max-width:310px}
}
.layers button{display:inline-flex;align-items:center;gap:5px;background:transparent;color:inherit;
 font:500 12px system-ui;padding:5px 6px;border:0;border-radius:5px;cursor:pointer}
.layers button:enabled:hover{background:var(--view-hover);color:var(--view-ink)}
button[aria-pressed=false]{opacity:.54;text-decoration:line-through}
i{width:9px;height:9px;border-radius:2px}
i.line{width:15px;height:3px}
small{margin-left:auto;cursor:help;font-size:11px;color:var(--view-muted);padding:1px 6px;font-variant-numeric:tabular-nums}
</style>
