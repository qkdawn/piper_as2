<script setup>
import {computed} from 'vue'
import {sampleAt} from '../library/archive.js'

const {channels,ms,duration}=defineProps({channels:Array,ms:Number,duration:Number})
const width=computed(()=>channels.length===2?940:460)
const scale=computed(()=>{
  const line=channels.length===1&&channels[0].metric!=='pose'
  const xy=(c,s)=>line?(Number.isFinite(s?.[c.metric])?[s.ms/1000,s[c.metric]]:null):s?.pose
  const points=channels.flatMap(c=>c.run.samples.map(s=>xy(c,s))).filter(Boolean)
  const xs=points.map(p=>p[0]),ys=points.map(p=>p[1])
  const x0=line?0:Math.min(...xs),x1=line?duration/1000:Math.max(...xs)
  const y0=Math.min(...ys),y1=Math.max(...ys)
  const w=width.value-78,h=148
  const kx=w/Math.max(.01,x1-x0),ky=h/Math.max(.01,y1-y0)
  const sx=line?kx:Math.min(kx,ky),sy=line?ky:Math.min(kx,ky)
  const cx=(x1+x0)/2,cy=(y1+y0)/2
  const x=v=>57+w/2+(v-cx)*sx,y=v=>14+h/2-(v-cy)*sy
  const ticks=[0,.25,.5,.75,1].map(a=>({
    x:57+w*a,y:14+h*a,
    horizontal:+(cx+(a-.5)*w/sx).toFixed(3),
    vertical:+(cy+(.5-a)*h/sy).toFixed(3),
  }))
  const paths=channels.map(c=>{
    let move=true
    return c.run.samples.map(s=>{
      const p=xy(c,s)
      if(!p){move=true;return ''}
      const op=move?'M':'L'
      move=false
      return op+x(p[0]).toFixed(2)+' '+y(p[1]).toFixed(2)
    }).join('')
  })
  return {ticks,paths,x,y,xy,line}
})
const cursors=computed(()=>channels.map(c=>{
  const {xy,x,y}=scale.value
  const p=xy(c,sampleAt(c.run,ms))
  return p&&{x:x(p[0]),y:y(p[1])}
}))
</script>

<template>
  <svg class="runChart" :viewBox="'0 0 '+width+' 194'" role="img" :aria-label="scale.line?'采样曲线':'平面轨迹'">
    <g v-for="(t,i) in scale.ticks" :key="i" fill="#536984" font-size="11">
      <path :d="'M'+t.x+' 14V162 M57 '+t.y+'H'+(width-21)" stroke="#dce5f0"/>
      <text :x="t.x" y="182" text-anchor="middle">{{ t.horizontal }}</text>
      <text x="49" :y="t.y+4" text-anchor="end">{{ t.vertical }}</text>
    </g>
    <line v-if="scale.line" :x1="scale.x(ms/1000)" :x2="scale.x(ms/1000)" y1="14" y2="162" stroke="#899fba"/>
    <g v-for="(c,i) in channels" :key="i">
      <path :d="scale.paths[i]" fill="none" :stroke="c.color" stroke-linejoin="round" stroke-width="1.8"/>
      <circle v-if="cursors[i]" :cx="cursors[i].x" :cy="cursors[i].y" r="5" :fill="c.color" stroke="white" stroke-width="1.7"/>
    </g>
  </svg>
</template>
