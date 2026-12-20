<script setup>
import {inject} from 'vue'
const bench=inject('bench')
defineProps({algorithm:String,wired:Boolean,locked:Boolean,compact:Boolean})
const build=defineModel('build',{type:Boolean,default:true})
const seconds=defineModel('seconds',{type:Number,default:30})
</script>

<template>
  <div class="sourceField">
    <label for="captureSource">采集方式</label>
    <select id="captureSource" :value="wired?'onboard':'collect'" :disabled="locked"
            @change="bench.open(bench.links[$event.target.value])">
      <option value="collect">无线采集</option>
      <option value="onboard">机载录制 · 有线同步</option>
    </select>
    <template v-if="wired">
      <label for="mapSeconds">录制时长</label>
      <select id="mapSeconds" v-model.number="seconds" :disabled="locked" title="到时自动结束采集并同步">
        <option value="15">15 秒</option><option value="30">30 秒</option><option value="60">1 分钟</option><option value="120">2 分钟</option>
      </select>
      <label for="buildAfter">同步后建图</label>
      <label for="buildAfter" class="buildOption" title="关闭后只保留原始录包">
        <input id="buildAfter" aria-label="同步后建图" v-model="build" :disabled="locked" type="checkbox">
        {{ build?'PCL ICP · 栅格与点云':'仅录制' }}
      </label>
    </template>
    <template v-else-if="!compact"><span>SLAM 建图</span><b>{{algorithm||'等待机载上报'}}</b></template>
    <template v-if="!compact"><span>保存原始数据</span><b>{{ wired?'机载与本机':'机载保留' }}</b></template>
  </div>
</template>

<style scoped>
.sourceField{
  display:grid;grid-template-columns:auto minmax(0,1fr);align-items:center;gap:8px 12px;
  margin:10px 0 8px;font-size:13px;color:var(--muted);line-height:20px
}
.sourceField :is(label,span){margin:0;white-space:nowrap}
.sourceField b,.sourceField .buildOption{font-weight:500;color:var(--ink)}
.sourceField select{min-width:0;width:100%;font-size:13px;height:32px}
.sourceField label.buildOption[for=buildAfter]{display:flex;align-items:center;gap:6px;color:var(--ink)}
@media(max-height:815px){
  .sourceField{gap:6px 10px;margin:8px 0}
  .sourceField select{height:30px}
}
</style>
