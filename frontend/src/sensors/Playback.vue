<script setup>
import {ref,shallowRef,computed,onMounted,onBeforeUnmount,watch} from 'vue'
import {useRouter,useRoute} from 'vue-router'
import {SvgIcon,sensorRequest as read} from '../workspace.js'
import {stamp} from './library.js'
import {fmt,num} from './format.js'
import Cloud from './Cloud.vue'
import Diagnostics from './Diagnostics.vue'

const props=defineProps({requested:String,visible:Boolean})
const router=useRouter(),route=useRoute()
const dialog=ref(),canvas=ref(),point=shallowRef()
const records=shallowRef([]),record=shallowRef(),snapshot=shallowRef({rows:[]})
const origin=ref('读取本机 rosbag2…'),note=ref(''),name=ref('')
const issue=ref(0),options=shallowRef([]),running=ref(false),position=ref(0),speed=ref(1)
const duration=computed(()=>record.value?.duration||0)
const quality=computed(()=>record.value?.quality)
const pc=computed(()=>snapshot.value.rows.find(r=>r.type.endsWith('/PointCloud2')))
const imu=computed(()=>snapshot.value.rows.find(r=>r.type.endsWith('/Imu')))
const frames=computed(()=>pc.value?.events||imu.value?.events||[])
const elapsed=computed(()=>note.value?'无法预览':!record.value?'读取中…':fmt(position.value/1000)+' / '+fmt(duration.value/1000)+' s')
const runtime=computed(()=>record.value?.indexed?'按需回放 · IMU 已抽样，未做全量时序检测':
  fmt(duration.value/1000,3)+' s · '+snapshot.value.rows.reduce((sum,r)=>sum+r.events.length,0)+' 条雷达消息')
const scanTime=ref(''),cloudTopic=ref(''),imuSource=ref('未录制雷达 IMU')
let closed=false,cursor
// Search arrival times, including simultaneous frames. No interpolation across gaps.
function countAt(events,ms){
  let a=0,b=events.length
  while(a<b){
    const i=(a+b)>>>1
    if(events[i][0]<=ms)a=i+1
    else b=i
  }
  return a
}

function traces(canvas,events,duration){
  const w=canvas.width=880,h=canvas.height=540
  const ctx=canvas.getContext('2d')
  const x=ms=>44+ms/Math.max(1,duration)*(w-52)
  ctx.font='bold 22px sans-serif'
  for(const [i,key] of ['x','y','z'].entries()){
    const ys=events.map(e=>e[2].linear_acceleration[key])
    const valid=ys.filter(Number.isFinite)
    if(!valid.length)continue
    const min=Math.min(...valid),max=Math.max(...valid),mid=(min+max)/2
    const center=(i+.5)*h/3
    ctx.fillStyle='#f4f7fb';ctx.fillRect(41,center-80,w-41,160)
    ctx.fillStyle=ctx.strokeStyle=['#008676','#3465e6','#d07423'][i]
    ctx.fillText(key.toUpperCase(),5,center+8)
    ctx.lineWidth=2;ctx.beginPath()
    ys.forEach((y,j)=>{
      if(!Number.isFinite(y))return
      const method=!j||!Number.isFinite(ys[j-1])||events[j][0]-events[j-1][0]>50?'moveTo':'lineTo'
      ctx[method](x(events[j][0]),center-(y-mid)*140/Math.max(.02,max-min))
    })
    ctx.stroke()
  }
  const bg=ctx.getImageData(0,0,w,h)
  return ms=>{
    ctx.putImageData(bg,0,0)
    ctx.fillStyle='#172b49';ctx.fillRect(x(ms),0,3,h)
  }
}

function jump(ms){
  running.value=false
  position.value=ms
}
function step(forward){
  const events=frames.value
  const i=forward?countAt(events,position.value):countAt(events,position.value-.0001)-1
  jump(events[Math.max(0,Math.min(events.length-1,i))][0])
}
function issues(quality,pc,imu){
  const labels={device_gap:'间隔过长',device_duplicate:'重复时间',device_backwards:'时间倒退',
    imu_unbracketed:'IMU 未覆盖首尾',imu_internal_gap:'IMU 中间缺帧',invalid_header:'消息时间无效',
    point_clock_mismatch:'逐点时基异常',point_time_flat:'逐点时间相同'}
  const options=[]
  for(const {stream,index,reasons} of quality.issues){
    const reason=reasons.filter(x=>!x.startsWith('arrival_'))
    if(!reason.length)continue
    const isCloud=stream==='cloud',row=quality[stream].frames[index-1]
    const label=reason.map(x=>labels[x]||'逐点时间无效').join('、')
    const delta=reason.includes('device_gap')?' '+fmt(row.device_delta_ms,1)+' ms':''
    const event=(isCloud?pc:imu).events[index-1]
    options.push({at:event[0],label:(isCloud?'点云':'IMU')+' #'+index+' · '+label+delta,
      priority:isCloud&&!!delta?0:1})
  }
  options.sort((a,b)=>a.priority-b.priority||a.at-b.at)

  return options
}
function update(ms){
  if(!record.value)return
  const {start:epoch,quality}=record.value
  const rows=snapshot.value.rows
  const cloud=pc.value,accel=imu.value
  for(const row of rows){
    const n=row.frames=countAt(row.events,ms)
    const event=row.events[n-1]
    row.sample=event?.[2];row.last_size=event?.[1]
    row.last_wall=event?(epoch+event[0])/1000:null
  }
  if(dialog.value.open)snapshot.value={rows}
  if(cloud){
    const n=cloud.frames||1
    const scan=quality?.cloud.frames[cloud.frames-1]
    const gap=x=>x==null?'—':fmt(x,2)+' ms'
    scanTime.value=scan?'点云 #'+n+'　设备间隔 '+gap(scan.device_delta_ms)+'　到达间隔 '+gap(scan.arrival_delta_ms)+
      '　逐点时间 '+(scan.point_range_ns?.map(t=>fmt(t/1e9,6)).join(' – ')||'—')+' s　IMU '+(scan.imu_covered?'已覆盖':'覆盖不足或未知'):'等待首帧'
    cloud.url='./replay-cloud?dataset='+encodeURIComponent(name.value)+'&frame='+n
    cloudTopic.value=(cloud.frames?'第 '+n+' / '+cloud.events.length+' 帧':'首帧预览')+'　·　'+fmt(cloud.events[n-1][0]/1000,3)+' s'
    point.value={...cloud,frames:n}
  }
  if(accel){
    cursor(ms)
    const a=accel.sample?.linear_acceleration
    imuSource.value=a?['x','y','z'].map(k=>k.toUpperCase()+' '+fmt(a[k],3)).join('　　'):'等待首帧'
  }
}

async function load(){
  records.value=await read('./library')
  if(closed)return
  if(!records.value.length){origin.value='未找到本地数据';throw Error('本地还没有已完成的录包')}
  name.value=props.requested==='latest'?records.value[0].name:props.requested
  const result=await read('./replay?dataset='+encodeURIComponent(name.value))
  if(closed)return
  record.value=result
  const rows=result.streams.map(s=>({...s,frames:0,hz:s.mean_hz,mbps:s.mean_mbps,interval_ms:s.mean_interval_ms,
    selected:true,supported:true,present:true,origin:[name.value],publishers:['rosbag2']}))
  snapshot.value={rows}
  origin.value=''
  if(imu.value)cursor=traces(canvas.value,imu.value.events,duration.value)
  if(quality.value){
    options.value=issues(quality.value,pc.value,imu.value)
    issue.value=options.value[0]?.at||0
  }
  update(0)
  running.value=duration.value>0&&props.visible
}
watch(position,update)
watch(running,(playing,_,cleanup)=>{
  if(!playing)return
  let last=performance.now()
  const timer=setInterval(()=>{
    const now=performance.now()
    position.value=(position.value+(now-last)*speed.value)%duration.value
    last=now
  },60)
  cleanup(()=>clearInterval(timer))
})
watch(()=>props.visible,visible=>{
  if(!visible){
    running.value=false
    dialog.value.close()
  }
})
onMounted(()=>load().catch(e=>{note.value=e.message}))
onBeforeUnmount(()=>{closed=true})
function inspect(){
  snapshot.value={rows:snapshot.value.rows}
  dialog.value.showModal()
}
function select(event){
  router.push({query:{...route.query,replay:event.target.value}})
}
</script>

<template>
<div id="playback">
    <div id="playTools"><div id="selectBag">
<SvgIcon name="data" :size="17"/>
<select id="bag" aria-label="本地录包" :value="name" @change="select">
  <option v-for="bag in records" :key="bag.name" :value="bag.name">{{ stamp(new Date(bag.created)) }}</option>
</select>
</div><div id="pointOptions"></div></div>
    <div id="playScene">
<Cloud replay :visible="visible" :point="point"/>
<footer id="cloudTopic">{{ cloudTopic }}</footer>
<div class="sub"><span id="origin">{{ origin }}</span><span id="note" role="status">{{ note }}</span></div>
</div>
    <aside id="playSide">
      <div class="ws-heading"><h2>录包概览</h2><button id="inspectPlayback" :disabled="!record" @click="inspect">通信质量与话题</button></div>
      <div id="bagSummary">
<div class="kpis">
<section><small>点云帧数</small><strong id="topics">{{ num(pc?.events.length) }}</strong></section>
<section><small>雷达 IMU 帧数</small><strong id="throughput">{{ num(record?.imuCount??imu?.events.length) }}</strong></section>
<section><small>点云均值 · Hz</small><strong id="rate">{{ fmt(pc?.hz) }}</strong></section>
<section><small>录制时长 · s</small><strong id="battery">{{ fmt(record?.duration/1000) }}</strong></section>
<section><small>IMU 均值 · Hz</small><strong id="alarm">{{ fmt(imu?.hz) }}</strong></section>
</div>
</div>
      <div id="signals">
<div id="imuPanel"><div class="bar"><h2 id="imuTitle">雷达 IMU 加速度</h2><div class="legend">独立刻度 · m/s²</div></div>
<canvas ref="canvas" :hidden="!imu" id="imu" width="600" height="140"></canvas><footer id="imuSource">{{ imuSource }}</footer></div>
</div>
      <div id="inspection">
<div class="timing" id="timing" v-if="quality">
  <b id="continuity" :class="quality.continuous?'good':'bad'">{{ !quality.sufficient?'样本不足':quality.continuous?'设备时间连续':'设备时间不连续' }}</b><span id="coverage">{{ '点云最大间隔 '+(quality.cloud.device.max_gap_ms==null?'—':fmt(quality.cloud.device.max_gap_ms,1)+' ms')+'　IMU 覆盖 '+quality.covered+' / '+quality.cloud.count+' 帧' }}</span>
  <select id="issue" v-model="issue" :hidden="!options.length" aria-label="定位设备时间异常">
    <option v-for="item in options" :key="item.label" :value="item.at">{{ item.label }}</option>
  </select>
  <button id="jump" :hidden="!options.length" @click="jump(issue)">跳转并暂停</button>
  <small id="scanTime">{{ scanTime }}</small>
</div>
</div>
    </aside>
    <div id="transportBar">
      <button type="button" class="ws-tool" id="previousScan" title="上一帧" aria-label="上一帧" :disabled="!frames.length||position<=frames[0][0]" @click="step(false)"><svg-icon name="prevFrame" :size="18"></svg-icon></button>
      <button id="play" :disabled="duration<=0" :data-playing="running" @click="running=!running" v-text="running?'暂停':'播放'"></button>
      <button type="button" class="ws-tool" id="nextScan" title="下一帧" aria-label="下一帧" :disabled="!frames.length||position>=frames.at(-1)[0]" @click="step(true)"><svg-icon name="nextFrame" :size="18"></svg-icon></button>
      <output id="elapsed" v-text="elapsed"></output>
      <input id="seek" type="range" min="0" :max="duration" step="any" :value="position" :disabled="duration<=0" aria-label="回放进度" @input="jump(Number($event.target.value))">
      <select id="speed" v-model.number="speed" aria-label="播放速度"><option value=".25">0.25×</option><option value=".5">0.5×</option><option value="1">1×</option><option value="2">2×</option></select>
    </div>
    <dialog class="ws-modal" id="replayDiagnostics" ref="dialog" aria-labelledby="diagnosticTitle">
      <div class="ws-heading"><h2 id="diagnosticTitle">通信质量与话题</h2><button class="ws-tool" aria-label="关闭话题详情" title="关闭话题详情" @click="dialog.close()"><SvgIcon name="close" :size="18"/></button></div>
      <Diagnostics replay :state="snapshot" :health="name" :runtime="runtime"/>
    </dialog>
  </div>
</template>
