<script setup>
import {onMounted,useTemplateRef,ref,shallowRef,watch} from 'vue'
import TwinPanel from '../../../frontend/src/components/TwinPanel.vue'
import {jointName} from './twin.js'
import {fmt} from './format.js'

const props=defineProps({active:Array,visible:Boolean})
const mode=ref(),anglesText=ref(),orientation=ref(),imuSource=ref(),odomSource=ref()
const jointSource=ref(),joints=shallowRef([]),battery=ref(),device=ref()
const headings=['关节','角度 rad','速度 rad/s','加速度','力矩 N·m','温度 °C','状态']
const imu=[],track=[]
const twin=useTemplateRef('twin')
let lastMotion=0,lastPos=0
const valid=v=>Array.isArray(v)&&v.every(Number.isFinite)
const imuCanvas=ref(),odomCanvas=ref()
function chart(canvas,items,xy){
  const ctx=canvas.getContext('2d'),w=canvas.width,h=canvas.height
  ctx.clearRect(0,0,w,h)
  ctx.strokeStyle='#dce7f0';ctx.lineWidth=1
  for(let i=0;i<=6;i++){ctx.beginPath();ctx.moveTo(0,i*h/6);ctx.lineTo(w,i*h/6);ctx.stroke()}
  if(!items.length){
    ctx.fillStyle='#677e97';ctx.font='19px sans-serif';ctx.fillText('暂无有效数据',w/2-55,h/2);return
  }
  const scale=Math.max(.5,...items.flat().map(Math.abs))
  if(xy){
    ctx.beginPath()
    for(const [x,y] of items)ctx.lineTo(w/2-y*h*.43/scale,h/2-x*h*.43/scale)
    ctx.strokeStyle='#3065da';ctx.lineWidth=3;ctx.stroke()
    const [x,y]=items.at(-1)
    ctx.fillStyle='#0b9177';ctx.beginPath();ctx.arc(w/2-y*h*.43/scale,h/2-x*h*.43/scale,6,0,Math.PI*2);ctx.fill()
  }else{
    for(const [axis,color] of ['#008676','#3465e6','#d07423'].entries()){
      ctx.strokeStyle=color;ctx.lineWidth=2;ctx.beginPath()
      items.forEach((v,i)=>ctx.lineTo(i*w/Math.max(1,items.length-1),h*(.5-.43*v[axis]/Math.max(11,scale))))
      ctx.stroke()
    }
  }
}

function displayRobot(){
  const find=(...topics)=>topics.map(t=>props.active.find(r=>r.topic===t&&r.sample)).find(Boolean)
  const sport=find('rt/sportmodestate','rt/lf/sportmodestate'),low=find('rt/lowstate','rt/lf/lowstate','rt/lowstate_raw')
  const primary=[low,sport].find(r=>{
    const q=r?.sample?.imu_state?.quaternion
    return valid(q)&&q.length===4&&Math.abs(Math.hypot(...q)-1)<.06
  })
  const values=primary?.sample.imu_state
  orientation.value=values?'四元数 wxyz　'+values.quaternion.map(x=>fmt(x,3)).join(' / ')+'\n角速度 rad/s　'+(values.gyroscope||[]).map(x=>fmt(x,3)).join(' / '):'四元数、角速度未收到'
  const motors=low?.sample?.motor_state
  if(props.visible)twin.value?.update(values?.quaternion,motors)
  const fsm=sport?.sample?.mode
  mode.value=fsm===0?'PASSIVE':fsm===3?'NORMAL_WALK':fsm===undefined?'FSM —':'FSM '+fsm
  const angles=values?.rpy
  anglesText.value=['横滚','俯仰','偏航'].map((x,i)=>x+' '+(valid(angles)?fmt(angles[i]*180/Math.PI)+'°':'—')).join('　')
  const a=values?.accelerometer
  if(!valid(a)||!a.some(Boolean)){imu.length=0;lastMotion=0}
  else if(primary.frames!==lastMotion){imu.push(a);if(imu.length>135)imu.shift();lastMotion=primary.frames}
  chart(imuCanvas.value,imu,false)
  imuSource.value=imu.length?primary.topic+' · '+a.map(x=>fmt(x)).join(' / '):'等待机身 IMU'
  const pos=sport?.sample?.position
  if(!valid(pos)||!sport?.sample?.imu_state?.quaternion?.some(Boolean)){track.length=0;lastPos=0}
  else if(sport.frames!==lastPos){track.push(pos.slice(0,2));if(track.length>900)track.shift();lastPos=sport.frames}
  chart(odomCanvas.value,track,true)
  odomSource.value=track.length?'XYZ (m)　'+pos.map(v=>fmt(v,3)).join(' / '):'坐标不可用'
  jointSource.value=motors?'LowState':'无关节数据'
  joints.value=(motors||[]).slice(0,12).map((m,i)=>[
    i+'　'+jointName(i),fmt(m.q,3),fmt(m.dq,3),fmt(m.ddq),fmt(m.tau_est),
    Array.isArray(m.temperature)?m.temperature.join(' / '):m.temperature,m.motorstate??'—'
  ])
  const b=find('rt/lf/bmsstate')?.sample,mb=find('rt/lf/mainboardstate')?.sample
  battery.value=Number.isFinite(b?.soc)?b.soc+'%':'—'
  device.value=[
    b?'BMS　'+fmt(b.bmsvoltage?.[0]/1000)+' V　'+fmt(b.current/1000)+' A　SOH '+(b.soh??'—')+'%':'BMS　未收到',
    Array.isArray(b?.temperature)?'电池温度　'+b.temperature.slice(0,4).join(' / ')+' °C':'',
    Array.isArray(mb?.temperature)?'主板温度　'+mb.temperature.slice(0,2).join(' / ')+' °C':'主板　未收到',
  ].filter(Boolean).join('\n')
}

onMounted(()=>{
  watch(()=>[props.active,props.visible],displayRobot,{immediate:true})
})
</script>

<template>
<TwinPanel :hidden="!visible" :angles="anglesText" :mode="mode" ref="twin"/>
<Teleport to="#telemetry" defer>
<div id="imuPanel"><div class="bar"><h2 id="imuTitle">IMU 加速度</h2><div class="legend">X　<b>Y</b>　<em>Z</em>　m/s²</div></div>
<canvas id="imu" ref="imuCanvas" width="600" height="140"></canvas><footer id="imuSource">{{ imuSource }}</footer></div>
<details class="orientation"><summary>四元数与角速度</summary><div id="orientation">{{ orientation }}</div></details>
<div class="grid lower">
<section><div class="bar"><h2 id="jointTitle">关节与电机</h2><small id="jointSource">{{ jointSource }}</small></div>
<div id="joints"><table><tbody>
  <tr><th v-for="label in headings" :key="label">{{ label }}</th></tr>
  <tr v-for="row in joints" :key="row[0]"><td v-for="(value,index) in row" :key="index">{{ value }}</td></tr>
</tbody></table></div></section>
<section><div class="bar"><h2 id="positionTitle">里程计轨迹</h2><small>XY · m</small></div><canvas id="odom" ref="odomCanvas" width="600" height="246"></canvas>
<footer id="odomSource">{{ odomSource }}</footer>
<div class="bar"><h2 id="deviceTitle">设备状态</h2><small>电量 <strong id="battery">{{ battery }}</strong></small></div><div id="device">{{ device }}</div>
</section>
</div>
</Teleport>
</template>
