<script setup>
import {ref,watch,onBeforeUnmount} from 'vue'
import {useElementVisibility} from '@vueuse/core'
import {SvgIcon} from '../workspace.js'
import {positions} from './pcd.js'
import {surface} from './surface.js'
import {glyph} from './library.js'

const props=defineProps({item:Object,interactive:Boolean,dimension:Number,track:Boolean,measure:Boolean})
const emit=defineEmits(['grid','error'])
const host=ref(),canvas=ref(),label=ref(''),failed=ref(false)
const visible=useElementVisibility(host)
const row=props.item
const id=encodeURIComponent(row.id)
const light=ref(false)
let view,grid,cloudReady=false
async function read(url,signal,decode=res=>res.json()){
  const res=await fetch(url,{signal})
  if(!res.ok||res.status===204)throw Error('预览不可用')
  return decode(res)
}
watch([visible,()=>props.dimension],async([active,dimension],_,cleanup)=>{
  if(!active)return
  const controller=new AbortController()
  const signal=controller.signal
  cleanup(()=>controller.abort())
  view??=surface(host.value,canvas.value,label,props.interactive)
  light.value=row.type==='map'&&row.hasGrid!==false&&dimension!==3
  failed.value=false
  try{
    if(light.value){
      grid??=await read('./maps/grid?id='+id,signal)
      if(signal.aborted)return
      view.grid(grid)
      view.dimension(2)
      view.track(props.track||!dimension)
      emit('grid',grid)
    }else if(cloudReady){
      view.dimension(3)
    }else{
      let points
      if(row.type==='sim'){
        const data=await read('./simulation/read?id='+id+'&at=0',signal)
        const scan=data.frames[0]?.scan
        if(!scan?.length)throw Error('无激光数据')
        points=scan.flatMap((v,i)=>[v*Math.cos(i*2*Math.PI/scan.length),v*Math.sin(i*2*Math.PI/scan.length),0])
      }else points=await read((row.type==='map'?'./maps/cloud?id=':'./library/preview?dataset=')+id,signal,positions)
      if(!signal.aborted){
        view.cloud(points)
        cloudReady=true
      }
    }
  }catch(e){
    if(!signal.aborted){failed.value=true;emit('error',e.message)}
  }
})
watch(()=>props.track,on=>view?.track(on))
watch(()=>props.measure,on=>view?.measure(on))
onBeforeUnmount(()=>view?.dispose())
defineExpose({reset:()=>view?.reset()})
</script>

<template>
<div ref="host" :class="{light}">
  <canvas ref="canvas" :hidden="failed"></canvas>
  <output v-if="interactive">{{ label }}</output>
  <SvgIcon v-if="failed" :name="glyph[item.type]" :size="44"/>
</div>
</template>
