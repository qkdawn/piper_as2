<script setup>
import {computed,ref} from 'vue'
import {fmt,num} from '../sensors/format.js'

const {state,runtime}=defineProps({state:Object,runtime:String})
const search=ref(''),filter=ref('')
function category(t){
  return t.includes('utlidar')?'雷达':/lowstate|sportmode|imu|joint/.test(t)?'机身':/board|bms|uwb/.test(t)?'设备':t.includes('video')?'视频':'其他'
}
const categories=computed(()=>[...new Set(state.rows.map(r=>category(r.topic)))])
const filtered=computed(()=>state.rows.filter(r=>
  (!filter.value||category(r.topic)===filter.value)&&
  (r.topic+' '+r.type).toLowerCase().includes(search.value.trim().toLowerCase())
).sort((a,b)=>a.topic.localeCompare(b.topic)))
const detail=r=>JSON.stringify({来源:r.origin,坐标系:r.frame,时间戳:r.stamp_kind,最近设备时间:r.stamp_last,
  最长间隔_ms:r.max_gap_ms,时戳回退:r.backwards,重复时戳:r.duplicates,时钟同步延迟_ms:r.latency_ms,
  估计遗漏tick:r.estimated_missing_ticks,解码失败:r.errors,异常:r.issues,消息:r.sample,QoS:r.qos},null,2)
</script>

<template>
  <div class="topicFilter">
    <input type="search" id="search" v-model="search" placeholder="搜索话题或消息类型" aria-label="搜索话题">
    <select v-if="categories.length>1||filter" id="category" v-model="filter" aria-label="话题分类">
      <option value="">全部分类</option><option v-for="c in categories" :key="c">{{ c }}</option>
    </select>
  </div>
  <div class="topicCount"><b>{{ filtered.length }} 个话题</b><span id="runtime">{{ runtime }}</span></div>
  <div id="rows">
    <details v-for="r in filtered" :key="r.topic" :data-name="r.topic" class="topic">
      <summary>
        <b>{{ r.topic }}</b>
        <small>{{ r.type }}</small>
        <div title="频率和负载为录制期间的平均值">
          <span>{{ fmt(r.mean_hz) }} Hz</span><span>{{ fmt(r.mean_mbps,3) }} Mbps</span>
          <span>{{ num(r.frames+(r.offset||0)) }} / {{ num(r.total) }} 帧</span>
        </div>
      </summary>
      <dl>
        <dt>发布者</dt><dd>{{ r.publishers.join(', ') }}</dd>
        <dt>最近收到</dt><dd>{{ r.last_wall?new Date(r.last_wall*1000).toLocaleTimeString('zh-CN',{timeZone:'Asia/Shanghai'}):'—' }}</dd>
        <dt>消息大小</dt><dd>{{ num(r.last_size) }} B</dd>
        <dt>平均间隔</dt><dd>{{ fmt(r.mean_interval_ms) }} ms</dd>
        <dt>P95 / P99 间隔</dt><dd>{{ fmt(r.p95_ms) }} / {{ fmt(r.p99_ms) }} ms</dd>
        <dt>最大间隔</dt><dd>{{ fmt(r.max_gap_ms) }} ms</dd>
        <dt>倒退 / 重复</dt><dd>{{ num(r.backwards) }} / {{ num(r.duplicates) }}</dd>
        <dt>中断 &gt; 2.5 s</dt><dd>{{ num(r.gaps_over_2500ms) }}</dd>
        <dt>解码错误</dt><dd>{{ num(r.errors) }}</dd>
      </dl>
      <details><summary>消息与时序</summary><pre>{{ detail(r) }}</pre></details>
    </details>
    <p v-if="!filtered.length" role="status">没有匹配的话题</p>
  </div>
</template>
