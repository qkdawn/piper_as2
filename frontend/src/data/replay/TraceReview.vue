<script setup>
import {computed,onBeforeUnmount,ref,shallowRef} from 'vue'
import {channel,metrics,readTrace,sampleAt,stepTime} from '../library/archive.js'
import {fmt,num} from '../../app/format.js'
import Timeline from './Timeline.vue'
import RunChart from './RunChart.vue'

const {id}=defineProps({id:String})
const ms=defineModel({type:Number,required:true})
const player=ref(),metric=ref(''),error=ref(''),run=shallowRef()
const controller=new AbortController()
readTrace(id,controller.signal).then(data=>{run.value=data}).catch(e=>{error.value=e.message})
onBeforeUnmount(()=>controller.abort())
const trace=computed(()=>channel(run.value,metric.value,'#2260ce'))
const chart=computed(()=>[trace.value])
const times=computed(()=>run.value.samples.map(s=>s.ms))
const sample=computed(()=>sampleAt(run.value,ms.value))
function step(direction){
  player.value.seek(stepTime(times.value,ms.value,direction)??(direction>0?run.value.duration:0))
}
</script>

<template>
  <div v-if="!run" id="libraryStatus" role="status">{{ error||'读取记录…' }}</div>
  <template v-else>
    <div class="traceScene">
      <select :value="trace.metric" @change="metric=$event.target.value" aria-label="回放指标">
        <option v-for="key in trace.options" :key="key" :value="key">{{ metrics[key] }}{{ key==='pose'?'':' · 时间（s）' }}</option>
      </select>
      <RunChart :channels="chart" :ms="ms" :duration="run.duration"/>
    </div>
    <aside id="playSide">
      <b>{{ run.topic }}</b>
      <span>{{ num(run.total) }} 帧 {{ run.total>times.length?' · 抽取 '+times.length+' 帧':'' }}</span>
      <dl class="traceFields">
        <dt>样本时间</dt><dd>{{ sample?fmt(sample.ms/1000,3)+' s':'等待首帧' }}</dd>
        <template v-if="trace.options.includes('pose')">
          <dt>坐标系</dt><dd>{{ run.frameId||'未标明' }}</dd>
          <template v-if="run.mapId"><dt>地图指纹</dt><dd :title="run.mapId">{{ run.mapId.slice(0,8) }}</dd></template>
          <dt>位置 X / Y · m</dt><dd>{{ sample?.pose?.slice(0,2).map(v=>fmt(v,3)).join(' / ')||'—' }}</dd>
          <dt>航向 · rad</dt><dd>{{ fmt(sample?.pose?.[2],3) }}</dd>
        </template>
        <template v-for="k in trace.options.filter(k=>k!=='pose')" :key="k">
          <dt>{{ metrics[k] }}</dt><dd>{{ k==='size'?num(sample?.size):fmt(sample?.[k],4) }}</dd>
        </template>
      </dl>
    </aside>
    <Timeline ref="player" v-model="ms" :duration="run.duration" :tracks="[['样本',times,trace.color]]" @step="step"
      :previous-disabled="ms<=0" :next-disabled="ms>=run.duration"/>
  </template>
</template>
