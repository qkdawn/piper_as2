<script setup>
import {computed, ref, shallowRef, inject, onMounted, onBeforeUnmount, watchEffect} from 'vue'
import {useDocumentVisibility} from '@vueuse/core'
import {SvgIcon} from '/workspace.js'
import TwinPanel from '../components/TwinPanel.vue'
import {posture} from '../../../web/navigation/gait.js'
import {Euler, Quaternion} from 'three'

const layout = inject('layout')
const visible = useDocumentVisibility()
const device = shallowRef()
const number=(n,suffix,places=0)=>Number.isFinite(n)?n.toFixed(places)+suffix:'—'
const date=d=>new Date(d).toLocaleDateString('zh-CN',{timeZone:'Asia/Shanghai'})
const time=d=>new Date(d).toLocaleTimeString('zh-CN',{hour12:false,timeZone:'Asia/Shanghai'})
const modes={0:'阻尼',1:'趴下',2:'站立',3:'普通步态',4:'跑步步态',5:'攀爬步态',12:'恢复站立',13:'机身高度控制',15:'机身姿态控制',23:'坐姿'}

const recordings=shallowRef([]), empty=ref('')
const status=computed(()=>device.value===undefined?'—':!device.value?'服务不可用':device.value.connected?'已连接':'未连接')
const motionMode=computed(()=>{
  const mode=device.value?.mode
  return mode==null?'—':modes[mode]||'FSM '+mode
})
function vector(field,size){
  return computed(()=>{
    const v=device.value?.[field]
    return device.value?.connected&&v?.length===size&&v.every(Number.isFinite)&&(size===3||v.some(Boolean))?v:null
  })
}
const angles=vector('rpy_deg',3), joints=vector('joints_rad',12)

const mode = computed(() => angles.value || joints.value ? '实时数据' : '模型预览')
const orientation = computed(() => ['横滚','俯仰','偏航'].map((k,i) => k+' '+number(angles.value?.[i],'°',2)).join('　　 '))
const controller = new AbortController()
const twin = ref()
const previewJoints = posture({truth:[0,0,0],motion:{vx:0,vy:0,w:0,down:0,phase:0,hz:1}}).joints
onMounted(() => {
  recent(controller.signal).then(list => {
    recordings.value = list
    empty.value = '暂无录制'
  }).catch(() => { empty.value = '录制列表暂不可用' })
  let last
  watchEffect(() => {
    const key = JSON.stringify([angles.value,joints.value])
    if (last === key) return
    last = key
    const q = angles.value && new Quaternion().setFromEuler(new Euler(...angles.value.map(x=>x*Math.PI/180),'ZYX'))
    twin.value?.update(q && [q.w,q.x,q.y,q.z], joints.value?.map(q=>({q})))
  })
})
onBeforeUnmount(() => {
  controller.abort()
})

watchEffect(cleanup=>{
  if(visible.value !== 'visible'){device.value=null;return}
  const lifetime=new AbortController()
  let timer
  cleanup(()=>{clearTimeout(timer);lifetime.abort()})
  async function poll(){
    const signal=AbortSignal.any([lifetime.signal,AbortSignal.timeout(1800)])
    let data=null
    try{
      const res=await fetch('/api/overview/live',{cache:'no-store',signal})
      if(res.ok)data=await res.json()
    }catch{}
    if(lifetime.signal.aborted)return
    device.value=data
    timer=setTimeout(poll,data?.connected?500:2000)
  }
  poll()
})
async function recent(signal){
  const response=await fetch('/api/overview',{cache:'no-store',signal})
  if(!response.ok)throw Error()
  const {recordings,sensors}=await response.json()
  return recordings.map(({name,created,count,seconds})=>({
    name,link:sensors+'/?replay='+encodeURIComponent(name),
    label:date(created)+'  '+time(created), title:date(created)+' '+time(created)+' · '+count+' 条消息',
    caption:'录制数据 · '+number(seconds,' s',2)
  }))
}

</script>
<template>
<div class="overview-grid">
<section class="model-card"><TwinPanel ref="twin" :preview-joints="previewJoints" :mode="mode" :angles="orientation" /></section>

<section class="device-card">
<div class="bar"><h2>设备状态</h2><small id="connection" :class="device?.connected && 'online'" v-text="status"></small></div>
<dl>
<div><dt>设备地址</dt><dd id="address" v-text="device?.ip || '—'"></dd></div>
<div><dt>运动状态</dt><dd id="motionMode" v-text="motionMode"></dd></div>
<div><dt>运动反馈</dt><dd id="feedback" v-text="number(device?.age_ms,' ms 前')"></dd></div>
</dl>
<h2 class="sensors-title">传感器</h2>
<dl>
<div><dt>横滚</dt><dd id="roll" v-text="number(angles?.[0], '°', 2)"></dd></div>
<div><dt>俯仰</dt><dd id="pitch" v-text="number(angles?.[1], '°', 2)"></dd></div>
<div><dt>偏航</dt><dd id="yaw" v-text="number(angles?.[2], '°', 2)"></dd></div>
<div><dt>关节反馈</dt><dd id="jointReading" v-text="joints ? '12 / 12' : '—'"></dd></div>
</dl>
<RouterLink class="drive-link" to="/real">进入真机控制</RouterLink>
</section>
<section class="recent" :hidden="layout.hideRecent"><div class="bar"><h2>最近工作</h2><RouterLink to="/sensors/?replay=latest#library">查看全部</RouterLink></div>
<div id="recentList">
  <RouterLink v-for="rec in recordings" :key="rec.name" :to="rec.link" :title="rec.title" class="asset-card scan">
    <span><SvgIcon name="scan" :size="24"/></span>
    <div><b v-text="rec.label"></b><small v-text="rec.caption"></small></div>
    <SvgIcon name="next"/>
  </RouterLink>
  <template v-if="!recordings.length">{{empty}}</template>
</div></section>
</div>
<section class="legs" :hidden="!joints"><div class="bar"><h2>关节角度</h2><small>单位 °</small></div>
<div id="legGrid">
  <div v-for="(leg,i) in ['右前腿','左前腿','右后腿','左后腿']" :key="leg">
    <b v-text="leg"></b>
    <div v-for="(part,j) in ['髋','大腿','小腿']" :key="part">{{part}}<span v-text="number(joints?.[i*3+j]*180/Math.PI,'°',1)"></span></div>
  </div>
</div></section>
</template>
