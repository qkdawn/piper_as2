<script setup>
import {computed,shallowReactive} from 'vue'
import {fmt,num} from './format.js'

const props=defineProps({state:Object,replay:Boolean,runtime:String,health:String,alarm:Number})
defineEmits(['select'])
const filters=shallowReactive({open:'',search:'',supported:true,category:''})
const selected=computed(()=>props.state.rows.filter(r=>r.selected))
function category(t){
  return t.includes('utlidar')?'雷达':/lowstate|sportmode|imu|joint/.test(t)?'机身':/board|bms|uwb/.test(t)?'设备':t.includes('video')?'视频':'其他'
}
const filtered=computed(()=>props.state.rows.filter(r=>
  (!filters.category||category(r.topic)===filters.category)&&(!filters.supported||r.supported)&&
  (r.topic+' '+r.type).toLowerCase().includes(filters.search.toLowerCase())
).sort((a,b)=>Number(b.selected)-Number(a.selected)||a.topic.localeCompare(b.topic)))

function status(r){
  return r.error||(!r.present?'发布已离线':!r.supported?'仅发现':!r.selected?'未订阅':r.fresh?
    (r.issues?.length?'字段异常':'实时'):r.frames?'中断':'等待首帧')
}
function detail(r){
  return JSON.stringify({来源:r.origin,订阅键:r.key,发布者可见:r.visible??'未知',坐标系:r.frame,时间戳:r.stamp_kind,最近设备时间:r.stamp_last,本机收到距今_ms:r.age_ms,
        最长间隔_ms:r.max_gap_ms,时戳回退:r.backwards,重复时戳:r.duplicates,时钟同步延迟_ms:r.latency_ms??'无可验证时基',
        相对积压_ms:r.relative_lag_ms,最大积压_ms:r.peak_lag_ms,主动暂停点云次数:r.preview_pauses,
        时间戳周期_ms:r.stamp_period_ms,估算跳过周期数含主动暂停:r.estimated_skips,
        估计遗漏tick:r.estimated_missing_ticks??'未测量',tick步长:r.tick_step,解码失败:r.errors,
        异常:r.issues,消息:r.fresh||props.replay?r.sample:null,QoS:r.qos},null,2)
}
</script>

<template>
<section class="quality"><div class="bar"><h2>{{ replay?"录包采样间隔":"通信质量" }}</h2><small id="runtime">{{ runtime }}</small><span v-if="!replay">更新中断 <strong id="alarm" :class="{bad:alarm}">{{ alarm }}</strong></span></div>
<div id="health">{{ health }}</div>
<div class="scroll"><table><thead><tr><th>订阅源</th><th>Hz</th><th>平均 ms</th><th>P95 ms</th><th>P99 ms</th><th>最大 ms</th><th>倒退 / 重复</th><th>中断</th><th>解码错误</th></tr></thead><tbody id="quality">
  <tr v-for="r in selected" :key="r.topic">
    <td>{{ r.topic }}</td><td>{{ fmt(r.hz) }}</td><td>{{ fmt(r.mean_interval_ms) }}</td>
    <td>{{ fmt(r.p95_ms) }}</td><td>{{ fmt(r.p99_ms) }}</td><td>{{ fmt(r.max_gap_ms) }}</td>
    <td>{{ r.backwards??'—' }} / {{ r.duplicates??'—' }}</td><td>{{ r.gaps_over_2500ms??'—' }}</td><td>{{ r.errors??'—' }}</td>
  </tr>
</tbody></table></div>
<footer v-if="replay">频率和间隔按本机录制时间计算，间隔超过 2.5 秒计作中断。</footer><footer v-else>按最近 10,000 个接收间隔统计，超过 2.5 秒计一次中断。</footer></section>
<section class="browser"><div class="bar"><h2>话题浏览器</h2>
<div class="right"><label><input id="only" type="checkbox" v-model="filters.supported"> 传感器</label>
<select id="category" v-model="filters.category" aria-label="分类"><option value="">全部分类</option><option>雷达</option><option>机身</option><option>设备</option><option>视频</option><option>其他</option></select>
<input id="search" v-model="filters.search" placeholder="搜索话题或消息类型" aria-label="搜索话题"></div></div>
<div class="scroll"><table><thead><tr><th>订阅</th><th>Topic / 类型</th><th>发布者</th><th>状态</th><th>Hz</th><th>Mbps</th><th>间隔 ms</th><th>累计帧</th><th>平均 Hz</th><th>字节</th><th>最近收到</th></tr></thead>
<tbody id="rows">
  <template v-for="r in filtered" :key="r.topic">
    <tr :data-name="r.topic" @click="filters.open=filters.open===r.topic?'':r.topic">
      <td><input type="checkbox" :aria-label="r.topic" :checked="r.selected" :disabled="replay||!r.supported"
        @click.stop @change="$emit('select',{topic:r.topic,enabled:$event.target.checked})"></td>
      <td>{{ r.topic }}<small>{{ r.type }}</small></td>
      <td>{{ r.publishers.join(', ')||(r.visible===false?'未发现':r.origin.join(', ')) }}</td>
      <td :class="replay?'recorded':r.selected?(r.fresh&&!r.issues?.length?'good':'bad'):''">{{ replay?'本地回放':status(r) }}</td>
      <td>{{ fmt(r.hz) }}</td><td>{{ fmt(r.mbps,3) }}</td><td>{{ fmt(r.interval_ms) }}</td>
      <td>{{ num(r.frames) }}</td><td>{{ fmt(r.mean_hz) }}</td><td>{{ num(r.last_size) }}</td>
      <td>{{ r.last_wall?new Date(r.last_wall*1000).toLocaleTimeString('zh-CN'):'—' }}</td>
    </tr>
    <tr v-if="filters.open===r.topic"><td colspan="11"><pre>{{ detail(r) }}</pre></td></tr>
  </template>
</tbody></table></div>
<footer v-if="replay">频率和负载为全段平均值。</footer><footer v-else>点击话题查看消息和时序。点云主动暂停也会导致跳帧。</footer>
</section>
</template>
