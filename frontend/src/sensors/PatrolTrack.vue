<script setup>
import {computed,ref,watch} from 'vue'

const {points,trace}=defineProps({points:Array,trace:Boolean})
const cursor=ref(0)
watch(()=>points,()=>{cursor.value=points.length-1},{immediate:true})
const projected=computed(()=>{
  const xs=points.map(p=>p[0]),ys=points.map(p=>p[1])
  const left=Math.min(...xs),bottom=Math.min(...ys)
  const width=Math.max(...xs)-left,height=Math.max(...ys)-bottom
  const scale=Math.min(306/Math.max(.1,width),148/Math.max(.1,height))
  return points.map(([x,y])=>[175+(x-left-width/2)*scale,94-(y-bottom-height/2)*scale])
})
const line=computed(()=>projected.value.map(p=>p.join(',')).join(' '))
const position=computed(()=>points[cursor.value]?.map(n=>n.toFixed(2)).join(' / '))
</script>

<template>
  <figure v-if="points.length">
    <svg viewBox="0 0 350 188" role="img" :aria-label="trace?'任务轨迹':'巡检站序示意'">
      <polyline :points="line" fill="none" stroke="#71c2fc" :stroke-dasharray="trace?null:'5 5'" stroke-width="2.3" stroke-linejoin="round"/>
      <template v-if="trace">
        <circle v-for="i in [0,points.length-1]" :cx="projected[i][0]" :cy="projected[i][1]" r="5" :fill="i?'#ffb657':'#35d0b2'"/>
        <circle :cx="projected[cursor][0]" :cy="projected[cursor][1]" r="6" stroke="#1452c2" fill="white" stroke-width="2"/>
      </template>
      <g v-else v-for="([x,y],i) in projected" :key="i" :transform="'translate('+x+' '+y+')'">
        <circle r="11" fill="#e9f4ff" stroke="#4595ed" stroke-width="1.5"/>
        <text text-anchor="middle" y="4" font-size="12" fill="#123a69">{{ i+1 }}</text>
      </g>
    </svg>
    <template v-if="trace">
      <input v-if="points.length>1" type="range" min="0" :max="points.length-1" v-model.number="cursor" aria-label="查看轨迹采样点">
      <figcaption><span>{{ cursor+1 }} / {{ points.length }} 点</span><span>X / Y　{{ position }} m</span></figcaption>
    </template>
    <figcaption v-else>站序示意 · 实际路径以规划为准</figcaption>
  </figure>
  <p v-else>本次任务未记录有效轨迹</p>
</template>

<style scoped>
figure{margin:0}
svg{display:block;width:100%;border-radius:8px;background-color:#11253d;background-image:linear-gradient(#9abce611 1px,transparent 1px),linear-gradient(90deg,#9abce611 1px,transparent 1px);background-size:22px 22px}
input{display:block;width:100%;margin:8px 0 0;padding:0;accent-color:var(--brand)}
figcaption,p{display:flex;justify-content:space-between;font-size:12px;color:var(--muted);margin-top:6px;font-variant-numeric:tabular-nums}
</style>
