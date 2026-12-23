<script setup>
import Button from '../../shared/ui/Button.vue'
import {computed, ref, watch} from 'vue'
import {sensorRequest} from '../../app/workspace.js'
const props = defineProps({activeId:String, maps:Array, locked:Boolean})
defineEmits(['select'])
const report=ref(null), log=ref(null), error=ref(''), busy=ref(false)
const selected=ref(''), source=ref('nav_localization'), page=ref(0)
const sources=computed(()=>report.value?.maps.find(m=>m.id===selected.value)?.logs??report.value?.logs??[])
watch(sources,logs=>{if(!logs.includes(source.value))source.value=logs[0]||''})
const mib = n => (n/1048576).toFixed(1)+' MiB'
const clockSkew=ref(false)
const date = n => new Date(n*1000).toLocaleString()
watch([selected,source],()=>{log.value=null;error.value=''})
async function query(readLog=false, index=page.value) {
  if(busy.value)return
  busy.value=true
  error.value=''
  log.value=null
  try {
    const params = new URLSearchParams(readLog?{mapId:selected.value,source:source.value}:{page:index})
    const data=await sensorRequest('/api/navigation/inspect?'+params,undefined,5500)
    if(readLog)log.value=data
    else {
      clockSkew.value=Math.abs(data.clock-Date.now()/1000)>60
      report.value=data
      page.value=index
      selected.value=data.maps.find(m=>m.id===props.activeId)?.id||data.maps[0]?.id||''
    }
  } catch(e){error.value=e.message}
  finally{busy.value=false}
}
</script>
<template>
 <details class="inspection" @toggle="e=>e.target.open&&query(false,0)">
  <summary>机载诊断、地图与日志</summary>
  <Button size="sm" variant="outline" type="button" :disabled="busy" @click="query(false,0)">刷新机载信息</Button>
  <span v-if="busy" role="status"> 正在读取…</span>
  <p v-if="error" role="alert">{{error}}</p>
  <template v-if="report">
   <p>运行 {{Math.floor(report.uptime/60)}} 分钟 · 1 分钟负载 {{report.load}} · 可用内存 {{mib(report.memory)}} · 磁盘剩余 {{mib(report.free)}}</p>
   <p>机载时间 {{date(report.clock)}} <strong v-if="clockSkew">与电脑时间相差超过一分钟，日志按机载时间显示</strong></p>
   <strong>机载地图 · {{report.total}} 张</strong>
   <div v-for="item in report.maps" :key="item.id" class="entry">
    <label><input v-model="selected" type="radio" :disabled="busy" :value="item.id">
     {{item.name||item.id}} {{item.id===activeId?'（当前）':''}}</label>
    <small>{{item.id.slice(0,8)}} · {{mib(item.bytes)}} · {{item.missing.length?'缺少 '+item.missing.join('、'):'栅格、点云及元数据齐备'}}</small>
    <Button size="sm" variant="outline" v-if="maps.some(m=>m.id===item.id)" type="button" :disabled="locked||busy" @click="$emit('select',item.id)">选为巡检地图（清空未提交点）</Button>
    <small v-else>本地无同 ID 地图</small>
   </div>
   <template v-if="report.total>8">
    <Button size="sm" variant="outline" type="button" :disabled="busy||!page" @click="query(false,page-1)">上一页</Button>
    <Button size="sm" variant="outline" type="button" :disabled="busy||(page+1)*8>=report.total" @click="query(false,page+1)">下一页</Button>
   </template>
   <div v-if="selected&&sources.length">
    <label>日志来源 <select v-model="source" :disabled="busy"><option v-for="name in sources" :key="name">{{name}}</option></select></label>
    <Button size="sm" variant="outline" type="button" :disabled="busy" @click="query(true)">读取所选地图日志</Button>
   </div>
   <small v-else-if="selected">此地图暂无机载日志</small>
   <template v-if="log">
    <small>最后写入 {{date(log.modified)}} · 最近最多 12 行</small>
    <pre>{{log.text||'暂无可显示的记录'}}</pre>
   </template>
  </template>
 </details>
</template>
<style scoped>
.inspection{margin-block:12px;min-width:0;overflow-wrap:anywhere;font-size:13px}
summary{cursor:pointer;font-weight:600;margin-bottom:8px}
.entry{display:flex;gap:6px;align-items:center;flex-wrap:wrap;padding:8px 0;border-bottom:1px solid var(--edge)}
strong{font-size:inherit}
pre{white-space:pre-wrap;max-height:220px;overflow:auto;background:#101925;color:#d9eee7;padding:10px;border-radius:6px}
</style>
