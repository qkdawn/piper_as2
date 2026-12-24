<script setup>
import {computed,ref,watch} from 'vue'
import {Check,Navigation,Repeat2,House} from '@lucide/vue'
import {routeProgress} from '../patrol/patrol.js'

const props=defineProps({state:Object,binding:Object,catalog:Array,routes:Array,compact:Boolean})
const progress=computed(()=>routeProgress(props.state))
const list=ref(null)
const pointKey=(x,y,yaw)=>JSON.stringify([x,y,yaw])
// Cache the map's catalog independently of incoming telemetry. Duplicate poses
// cannot identify a saved point from the executor's coordinates alone.
const byPose=computed(()=>{
 const index=new Map()
 for(const p of props.catalog){
   const key=pointKey(p.x,p.y,p.yaw==null?null:p.yaw*Math.PI/180)
   index.set(key,index.has(key)?null:p)
 }
 return index
})
const stations=computed(()=>{
 const {mapId,version,mapVersion,kind,returnHome}=props.state
 const waypoints=props.state.waypoints??[]
 const revision=version??mapVersion
 const matchesMap=props.binding&&mapId===props.binding.id&&(!revision||revision===props.binding.version)
 return waypoints.map(([x,y,yaw],i)=>{
   const home=kind==='return'||(returnHome&&i===waypoints.length-1)
   const point=matchesMap?byPose.value.get(pointKey(x,y,yaw)):null
   return {home,id:point?.id,name:home?'返回起点':point?.name||'站点 '+(i+1),
     position:x.toFixed(2)+', '+y.toFixed(2),
     heading:yaw==null||props.state.auto_yaw?.[i]?'自由朝向':(yaw*180/Math.PI).toFixed(1)+'°'}
 })
})
const title=computed(()=>{
 const stops=stations.value.filter(s=>!s.home)
 if(!stops.length)return props.state.kind==='return'?'返航':'导航任务'
 const matches=props.routes.filter(route=>route.loops===progress.value.loops&&route.stops.length===stops.length&&
   route.stops.every((s,i)=>s.pointId===stops[i].id))
 if(matches.length===1)return matches[0].name
 return stops.length===1?'单点导航':'多点巡检'
})
watch([list,()=>progress.value.active,()=>props.compact],([el,i])=>{
 const row=el?.children[i]
 if(!row)return
 const top=row.offsetTop,bottom=top+row.offsetHeight
 if(top<el.scrollTop)el.scrollTop=top
 else if(bottom>el.scrollTop+el.clientHeight)el.scrollTop=bottom-el.clientHeight
},{flush:'post'})
</script>

<template>
 <section class="routeExecution live-route" aria-label="执行端巡检路线">
  <div class="route-name">
   <b>{{title}}</b>
   <span v-if="progress.loops>1"><Repeat2 :size="14"/>第 {{progress.loop}} / {{progress.loops}} 圈</span>
  </div>
  <div class="progress-caption">
   <span role="status" id="patrolProgress" :data-completed="progress.completed">执行端路线 · 已完成 {{progress.completed}} / {{progress.total}} 站</span>
   <small v-if="state.mapId" :title="'地图 '+state.mapId">{{binding?.id===state.mapId?binding.name:state.mapId.slice(0,8)}}</small>
  </div>
  <progress v-if="progress.total" :value="progress.completed" :max="progress.total" aria-label="任务进度"/>
  <ol ref="list" :class="{compact}">
   <li v-for="(station,i) in stations" :key="i" :aria-current="i===progress.active?'step':undefined" :class="{done:i<progress.visited}">
    <div class="marker">
     <Check v-if="i<progress.visited" :size="15"/>
     <House v-else-if="station.home" :size="14"/>
     <template v-else>{{i+1}}</template>
    </div>
    <div class="station">
     <b>{{station.name}}</b>
     <small>{{station.position}} m · {{station.heading}}</small>
    </div>
    <div class="current" v-if="i===progress.active"><Navigation :size="13"/>当前站</div>
    <small v-else-if="i<progress.visited">已完成</small>
   </li>
  </ol>
 </section>
</template>

<style scoped>
.live-route{font-variant-numeric:tabular-nums;min-width:0}
.route-name,.progress-caption,.current,.route-name span{display:flex;align-items:center;gap:6px}
.route-name,.progress-caption{justify-content:space-between}
.route-name b{font-size:16px}
.route-name span,.progress-caption,small{font-size:12px;color:var(--muted);font-weight:400}
.route-name span,.progress-caption span{flex:none}
.progress-caption{margin:10px 0 7px}
.progress-caption small,.station b{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.live-route progress{display:block}
.live-route ol{position:relative;max-height:clamp(148px,calc(100dvh - 462px),410px);scrollbar-width:thin;overscroll-behavior:contain}
.live-route .compact li:not([aria-current]){display:none}
.live-route li{align-items:center;gap:12px;padding:7px 10px;margin:2px 0;border-radius:9px;min-height:48px;box-sizing:border-box}
.live-route li[aria-current]{background:var(--tint);color:var(--ink)}
.marker{display:grid;place-items:center;flex:none;width:24px;height:24px;border-radius:50%;background:var(--field);font-weight:600;color:var(--muted)}
.done .marker{background:color-mix(in srgb,var(--positive) 12%,transparent);color:var(--positive)}
.done b{color:var(--muted)}
li[aria-current] .marker{background:var(--brand);color:white}
.station{flex:1;min-width:0;display:grid;gap:2px}
.station b{font-size:14px;font-weight:550}
.current{font-size:12px;color:var(--accent)}
</style>
