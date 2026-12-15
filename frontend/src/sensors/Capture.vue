<script setup>
import {computed,ref,shallowRef,onMounted,onBeforeUnmount,watch} from 'vue'
import {useEventListener} from '@vueuse/core'
import {SvgIcon,sensorRequest} from '../workspace.js'
import {useRtc} from '../stores/rtc.js'
import {browserPreview} from './capture.js'
import Cloud from './Cloud.vue'
import Diagnostics from './Diagnostics.vue'
import TaskDesk from './TaskDesk.vue'
import Telemetry from './Telemetry.vue'
import {fmt,num} from './format.js'

const rtc=useRtc()
const snapshot=shallowRef({rows:[]}),selected=ref([]),command=ref(''),notice=ref('')
const source=ref('wifi'),taskMode=ref(null),view=ref('cloud'),ready=ref(false)
const expanded=ref(false),dialog=ref(),picture=ref(),inspecting=ref('channels')
const views=[['cloud','scan','实时点云'],['camera','cam','前置相机'],['robot','dog','机身姿态']]
const labels={channels:'通信与话题',telemetry:'关节与传感器',connectionInfo:'连接详情'}
const enlarge=computed(()=>expanded.value?'退出放大':'放大画面')
useEventListener(document,'keydown',event=>{
  if(event.key==='Escape'&&!dialog.value.open)expanded.value=false
})
function inspect(key){
  inspecting.value=key
  dialog.value.showModal()
}
const busy=computed(()=>!!command.value)
const connected=computed(()=>!!snapshot.value.source)
const active=computed(()=>snapshot.value.rows.filter(r=>r.fresh))
const missing=computed(()=>snapshot.value.rows.filter(r=>r.selected&&r.frames&&!r.fresh))
const rec=computed(()=>snapshot.value.record||{})
const pc=computed(()=>active.value.find(r=>r.sample?.valid_points))
const imu=computed(()=>active.value.find(r=>r.topic.includes('lidar')&&r.topic.includes('imu'))||
  active.value.find(r=>r.sample?.imu_state?.accelerometer))
const reading=(value,unit)=>Number.isFinite(value)?value.toFixed(1)+' '+unit:'—'
const bodyOnly=ref(false)
const bodyOption=computed(()=>source.value==='bridge'&&snapshot.value.body_option)
const sources={bridge:'本地 DDS 桥',rtc:'WebRTC',wifi:'CycloneDDS 无线',wired:'CycloneDDS 有线'}
const available=key=>!snapshot.value.sources||snapshot.value.sources.includes(key)
const link={live:'接收中',waiting:'等待数据',offline:'未预览',connecting:'启动中'}
const captions={cloud_livox_mid360:'雷达点云',imu_livox_mid360:'雷达 IMU',lowstate:'底层状态',sportmodestate:'运动状态'}
function caption(topic){
  const label=captions[topic.split('/').pop()]
  return label?label+(topic.includes('/lf/')?' · 低频':''):topic
}
const candidates=computed(()=>{
  const {rows,record}=snapshot.value
  return rows.filter(r=>r.recordable&&r.selected&&(record?.recording?r.frames:r.fresh)).map(r=>r.topic).sort()
})

watch(candidates,(topics,previous)=>{
  const chosen=rec.value.recording?rec.value.topics:previous?.length?selected.value:topics
  selected.value=topics.filter(topic=>chosen.includes(topic))
})
const checks=computed(()=>{
  const a=snapshot.value
  const results=Object.entries(a.checks||{}).map(([name,reason])=>(reason?'× ':'✓ ')+name+'　'+(reason||'正常'))
  return [a.error,...results].filter(Boolean).join('\n')
})
const rtt=ref()
const origin=computed(()=>{
  const state=snapshot.value
  const sources=[...new Set(active.value.flatMap(r=>r.origin).map(s=>s.replace(/^tcp\//,'').split(':')[0]))]
  return connected.value?[state.interface,state.ip,state.domain!=null?'域 '+state.domain:null,
      sources.length?'来源 '+sources.join(' / '):'等待传感器','本机查询 '+fmt(rtt.value,0)+' ms'].filter(Boolean).join('　·　'):''
})
const runtime=computed(()=>snapshot.value.status==='live'?'接收中　会话 '+(snapshot.value.uptime||0)+' s':link[snapshot.value.status]||'未连接')
const health=computed(()=>{
  const a=snapshot.value
  return a.source?['网卡接收 '+fmt(a.net,1)+' Mbps','采集进程 CPU '+fmt(a.cpu,1)+'%','内存 '+fmt(a.memory,1)+' MiB','系统内存 '+fmt(a.host_ram,1)+'%','接收队列溢出 '+(a.overflow??'—'),'点云主动暂停 '+(a.rows.find(r=>r.preview_pauses!=null)?.preview_pauses??'—')+' 次','录制丢弃 '+(a.record?.dropped||0)].join('　·　'):'暂无实时统计'
})
const recStatus=computed(()=>{
  const rec= snapshot.value.record||{}
  if(!rec.dataset)return rec.error
  return fmt(rec.seconds,1)+' s · '+num(rec.written)+' 条 · '+fmt(rec.bytes/1048576,1)+' MiB · '+(rec.parts||1)+' 个分片'+(rec.dropped?' · 丢弃 '+rec.dropped:'')+(rec.error?' · '+rec.error:'')
})
let preview,polling=false,closed=false,timer,generation=0
const video=computed(()=>snapshot.value.source==='rtc'&&view.value==='camera'&&active.value.some(r=>r.topic==='webrtc/video'&&r.sample))
watch(snapshot,state=>{
  if(taskMode.value===null||state.source)taskMode.value=!state.source
  if(state.source){source.value=state.source;bodyOnly.value=!!state.body_only}
  else if(!available(source.value))source.value=state.sources?.[0]||''
  if(!ready.value&&state.sources){
    ready.value=true
    if(!state.source&&rtc.connected&&available('rtc'))source.value='rtc'
    if(source.value==='rtc')view.value='camera'
  }
  if(preview&&state.source!=='rtc'){
    preview.close()
    preview=null
  }
  preview?.update(state.rows)
})
async function send(cmd,data={}){
  if(command.value||closed)return
  command.value=cmd;generation++;notice.value=''
  if(cmd==='stop'){
    const {settings,sources}=snapshot.value
    snapshot.value={status:'offline',source:'',rows:[],settings,sources}
  }
  try{
    if(cmd==='start'&&data.source==='rtc'){
      preview=await browserPreview(rtc,picture.value)
      if(closed)return preview.close()
      data.owner=preview.owner
    }
    snapshot.value=await sensorRequest('./'+cmd,data,12000)
  }catch(e){notice.value=e.message}
  finally{command.value=''}
}
async function poll(){
  if(polling||command.value)return
  polling=true
  const saved=generation
  try{
    const begin=performance.now()
    if(preview&&!rtc.connected)throw Error('浏览器 WebRTC 已断开')
    const data=await sensorRequest(preview?'./rtc':'./state',preview?.batch(),1300)
    if(saved===generation){
      snapshot.value=data
      rtt.value=performance.now()-begin
      if(data.browserPending&&!preview&&!notice.value){
        try{
          preview=await browserPreview(rtc,picture.value)
          if(closed)preview.leave()
        }catch(e){notice.value=e.message}
      }
    }
  }catch(e){
    if(saved===generation)snapshot.value={status:'offline',error:e.message||'本机采集服务未响应',rows:[]}
  }finally{polling=false}
}

watch(()=>rtc.connected,on=>{
  if(on&&!connected.value&&!busy.value&&available('rtc')){source.value='rtc';view.value='camera'}
})
onMounted(()=>{
  timer=setInterval(poll,350)
  poll()
})
onBeforeUnmount(()=>{
  closed=true
  generation++
  clearInterval(timer)
  preview?.leave()
})
</script>

<template>
<TaskDesk v-model="taskMode" :live="connected"/>
<Teleport to="#pageActions" defer>
  <div class="right capture-head" id="previewHead" :hidden="!!taskMode">
    <span id="link" :class="snapshot.status">{{ link[snapshot.status]||'未预览' }}</span>
    <button id="preview-toggle" :class="{on:connected}" :disabled="busy||rec.recording||(!connected&&(!source||!available(source)))"
      @click="connected?send('stop'):send('start',{source,body_only:!!bodyOption&&bodyOnly})">
      {{ command==='start'?'启动中':command==='stop'?'停止中':connected?'停止预览':'开始预览' }}
    </button>
  </div>
</Teleport>
<div id="recordingPanel" :hidden="!!taskMode">
<div id="captureDesk" :class="{'max-stage':expanded}" :data-view="view" :data-ready="ready?'1':null">
  <div class="capture-tools">
    <div class="ws-switch" role="group" aria-label="采集画面">
      <button v-for="[key,icon,label] in views" :key="key" :data-view="key" :aria-pressed="view===key" @click="view=key">
        <SvgIcon :name="icon"/>{{ label }}
      </button>
    </div>
    <div id="cloudOptions" :hidden="view!=='cloud'"></div>
    <button class="ws-tool" :title="enlarge" :aria-label="enlarge" :aria-pressed="expanded" @click="expanded=!expanded">
      <SvgIcon :name="expanded?'close':'expand'" :size="18"/>
    </button>
  </div>
  <div id="captureStage">
    <div id="cameraPane" :hidden="view!=='camera'">
      <span id="cameraMsg">{{ source!=='rtc'?'请选择 WebRTC 数据源':connected?'等待视频':'未开始预览' }}</span>
      <section class="video" :hidden="!video" id="video">
        <div class="bar"><h2>前置相机</h2><small>WebRTC</small></div>
        <video ref="picture" id="picture" autoplay muted playsinline aria-label="实时视频"></video>
      </section>
    </div>
    <Cloud :visible="view==='cloud'" :point="pc" :state="snapshot"/>
    <Telemetry :visible="view==='robot'" :active="active"/>
  </div>
  <aside class="capture-side">
    <div class="ws-heading"><h2>采集配置</h2><button id="openSettings" @click="inspect('connectionInfo')">连接详情</button></div>
    <div id="captureSource">
      <select id="source" v-model="source" :disabled="busy||connected" aria-label="预览数据源"
        @change="view=source==='rtc'?'camera':view==='camera'?'cloud':view">
        <option v-for="(label,key) in sources" :key="key" :value="key" :disabled="!available(key)">
          {{ label }}{{ available(key)?'':' · 未配置' }}
        </option>
      </select>
      <label id="body-option" :hidden="!bodyOption"><input id="body-only" v-model="bodyOnly" type="checkbox" :disabled="busy||connected">仅预览机身</label>
    </div>
    <div class="reading-list">
      <div><SvgIcon name="scan" :size="17"/>点云频率<b id="cloudHz">{{ reading(pc?.hz,'Hz') }}</b></div>
      <div><SvgIcon name="pulse" :size="17"/>IMU 频率<b id="imuHz" :title="imu?.topic">{{ reading(imu?.hz,'Hz') }}</b></div>
      <div><SvgIcon name="data" :size="17"/>实时话题<b id="liveCount">{{ active.length }} / {{ snapshot.rows.length }}</b></div>
      <div><SvgIcon name="wifi" :size="17"/>接收负载<b id="loadRate">{{ active.length?reading(active.reduce((n,r)=>n+r.mbps,0),'Mbps'):'—' }}</b></div>
    </div>
    <div class="record-block">
      <div class="ws-heading"><h2>数据录制</h2><span id="storage">{{ Number.isFinite(rec.free)?'可用 '+reading(rec.free/1073741824,'GiB'):'' }}</span></div>
      <div id="recordChoices"><span>暂无可录制话题</span>
        <div id="recTopics">
          <label v-for="topic in candidates" :key="topic" :title="topic">
            <input type="checkbox" :value="topic" :aria-label="topic" v-model="selected" :disabled="rec.recording">{{ caption(topic) }}
          </label>
        </div>
      </div>
      <div id="recordActions">
        <button id="record" :hidden="rec.recording" :disabled="busy||rec.recording||!selected.length" @click="send('record',{topics:selected})">开始录制</button>
        <button id="finish" :hidden="!rec.recording" :disabled="busy||!rec.recording" @click="send('finish')">结束并保存</button>
      </div>
      <div id="recordInfo">
        <div id="recStatus" :hidden="!rec.dataset&&!rec.error">{{ recStatus }}</div>
        <details id="recordDetails" :hidden="!rec.dataset">
          <summary>本地数据集</summary><pre id="datasets">{{ rec.dataset }} · {{ fmt(rec.disk_bytes/1048576,1) }} MiB</pre>
          <a class="action" :hidden="rec.recording" :href="'./?replay='+encodeURIComponent(rec.dataset)">本地回放</a>
        </details>
      </div>
    </div>
    <div id="inspections">
      <button data-inspect="topics" @click="inspect('channels')"><SvgIcon name="layers" :size="17"/>通信与话题<SvgIcon name="next" :size="15"/></button>
      <button data-inspect="telemetry" @click="inspect('telemetry')"><SvgIcon name="joints" :size="17"/>关节与传感器<SvgIcon name="next" :size="15"/></button>
      <a :title="rec.dataset||'本地录包与地图'" href="./?replay=latest#library"><SvgIcon name="data" :size="17"/>数据中心<SvgIcon name="next" :size="15"/></a>
    </div>
  </aside>
  <div class="capture-foot">
    <span id="streamLabel">{{ sources[source]||'AS2' }}</span>
    <span id="streamInfo"><span id="note" role="status">{{ notice||snapshot.error||(missing.length?'中断 '+missing.map(r=>r.topic).join(' · '):'') }}</span></span>
    <span id="recordState" :class="{active:rec.recording}">{{ rec.recording?'录制中 · '+reading(rec.seconds,'s'):rec.dataset?'录制已结束':'未录制' }}</span>
  </div>
  <dialog class="ws-modal" id="inspector" ref="dialog" aria-labelledby="inspectTitle" :data-content="inspecting">
    <div class="ws-heading">
      <h2 id="inspectTitle">{{ labels[inspecting] }}</h2>
      <button class="ws-tool" title="关闭" aria-label="关闭" @click="dialog.close()"><SvgIcon name="close" :size="18"/></button>
    </div>
    <div id="channels" :hidden="inspecting!=='channels'">
      <Diagnostics :state="snapshot" :alarm="missing.length" :health="health" :runtime="runtime" @select="send('select',$event)"/>
    </div>
    <div id="telemetry" :hidden="inspecting!=='telemetry'"></div>
    <div id="connectionInfo" :hidden="inspecting!=='connectionInfo'">
      <pre id="checks" role="status" style="white-space:pre-wrap">{{ checks }}</pre>
      <span id="origin">{{ origin }}</span><details><summary>高级连接参数</summary><pre id="settings">{{ JSON.stringify(snapshot.settings||{},null,2) }}</pre></details>
      <footer id="cloudTopic">{{ pc?fmt(pc.last_size/1048576)+' MiB · '+fmt(pc.mbps,1)+' Mbps · 积压 '+fmt(pc.relative_lag_ms,0)+' ms':'' }}</footer>
    </div>
  </dialog>
</div>
</div>
</template>
