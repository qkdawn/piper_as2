<script setup>
import {shallowRef,onMounted,onScopeDispose} from 'vue'
import {SvgIcon} from '../workspace.js'
import {positions} from './pcd.js'

const props=defineProps({item:Object})
const {item}=props
const number=n=>n.toLocaleString('zh-CN')
// Project actual LiDAR samples into a compact, non-persistent preview.
function plotCloud(canvas,xyz){
  if(!xyz.length)return false
  const ctx=canvas.getContext('2d'),w=canvas.width,h=canvas.height
  const projected=[]
  for(let i=0;i<xyz.length;i+=3){
    const x=xyz[i],y=xyz[i+1],z=xyz[i+2]
    if(Math.hypot(x,y,z)<.25)continue
    // Use the playback camera's initial azimuth and elevation.
    const depth=.47*x-.882*y
    projected.push([.882*x+.47*y,.548*depth-.836*z,z])
  }
  if(!projected.length)return false
  const range=axis=>{
    const vals=projected.map(p=>p[axis]).sort((a,b)=>a-b)
    return [vals[Math.floor(vals.length*.005)],vals[Math.floor(vals.length*.995)]]
  }
  const [left,right]=range(0),[top,bottom]=range(1),[low,high]=range(2)
  const scale=Math.min(.86*w/Math.max(.1,right-left),.78*h/Math.max(.1,bottom-top))
  for(const [x,y,z] of projected){
    const t=Math.max(0,Math.min(1,(z-low)/Math.max(.1,high-low)))
    ctx.fillStyle='hsl('+(198-t*112)+' 95% 65%)'
    ctx.fillRect(w/2+(x-(left+right)/2)*scale,h/2+(y-(bottom+top)/2)*scale,3.6,3.6)
  }
  return true
}
function plotGrid(canvas,grid){
  const ctx=canvas.getContext('2d'),{width:w,height:h,pixels}=grid
  const scale=Math.min((canvas.width-36)/w,(canvas.height-36)/h)
  ctx.translate((canvas.width-w*scale)/2,(canvas.height+h*scale)/2)
  ctx.scale(scale,-scale)
  for(let i=0;i<pixels.length;i++){
    if(pixels[i]===127)continue
    ctx.fillStyle=pixels[i]===0?'#324d70':'#fff'
    ctx.fillRect(i%w,Math.floor(i/w),1.12,1.12)
  }
  return true
}

async function preview(item,canvas,signal){
  const bag=item.type==='bag'
  const url=(bag?'./library/preview?dataset=':item.pcd?'./maps/cloud?id=':'./maps/grid?id=')+encodeURIComponent(item.name)
  const res=await fetch(url,{signal})
  if(!res.ok||res.status===204)return
  const data=bag||item.pcd?await positions(res):await res.json()
  if(signal.aborted||!(bag||item.pcd?plotCloud(canvas,data):plotGrid(canvas,data)))return
  if(!bag){
    const size=item.pcd?number(data.length/3)+' 个点':data.resolution*100+' cm / 格'
    item.meta=item.date?item.meta+' · '+size:data.width+' × '+data.height+' 格　·　'+size
  }
  return true
}

const bag=item.type==='bag',symbol=bag?'scan':'map',thumbnail=shallowRef(),ready=shallowRef(false)
// Only request visible previews. Vue tears down both observation and in-flight IO on unmount.
const controller=new AbortController()
const observer=new IntersectionObserver(entries=>{
  if(!entries.some(e=>e.isIntersecting))return
  observer.disconnect()
  preview(item,thumbnail.value,controller.signal).then(ok=>{ready.value=!!ok}).catch(()=>{}) // Keep the file icon when no preview is available.
})
onMounted(()=>observer.observe(thumbnail.value.parentNode))
onScopeDispose(()=>{observer.disconnect();controller.abort()})
</script>

<template>
<article :class="['resource',item.type]">
  <a class="resourceMain" :title="bag?item.name:item.title" :href="item.href">
    <div class="thumbnail">
      <SvgIcon v-if="!ready" :name="symbol" :size="38"/>
      <canvas ref="thumbnail" width="720" height="340" :hidden="!ready" aria-hidden="true"></canvas>
    </div>
    <span class="kind"><SvgIcon :name="symbol" :size="15"/><span>{{ item.label }}</span></span>
    <div class="resourceBody"><b>{{ item.title }}</b><span class="resourceMeta">{{ item.meta }}</span></div>
  </a>
  <div class="resourceActions">
    <a :href="item.href"><SvgIcon :name="bag?'play':'map'"/>{{ item.action }}</a>
    <a :href="item.more" :download="bag?null:item.pcd?item.name+'.pcd':'as2-map.zip'">
      <SvgIcon :name="bag?'layers':'download'"/>{{ item.secondary }}
    </a>
  </div>
</article>
</template>
