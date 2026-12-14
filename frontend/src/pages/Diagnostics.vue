<script setup>
import {ref, computed, reactive, onMounted, onUnmounted, useTemplateRef, inject} from 'vue'
import {useDiagnosticRtc, useRtc} from '../stores/rtc'
import DeviceLayout from '../components/DeviceLayout.vue'

const config = inject('config')
const standalone = config.entry === 'diagnostics'
const rtc = standalone ? useRtc() : useDiagnosticRtc()
const prefix = standalone ? '' : '/diagnostics'
const form=reactive({target:config.sn,source:config.discoveryIp ?? config.source,key:''})
const state=ref({}), action=ref(''), time=ref('—'), stamp=ref('')
const checked=ref(''), message=ref(''), badge=ref('正在检查连接')
const connected=computed(()=>Boolean(state.value.connected))
const busy=computed(()=>Boolean(action.value))
const locked=computed(()=>busy.value||connected.value)
const photo=useTemplateRef('photo')
const clear=()=>{checked.value=message.value=''}
const lifetime=new AbortController()
function update(data){
  state.value=data
  badge.value=connected.value?'已连接':'未连接'
  time.value=connected.value?new Date().toLocaleTimeString():'—'
  message.value=data.warning||''
  if(!connected.value)clearPhoto()
}
function clearPhoto(){
  stamp.value=''
  if(photo.value)photo.value.width=0
}
async function snapshot(response){
  const image=await createImageBitmap(await response.blob())
  try{
    const canvas=photo.value
    if(!canvas)return
    canvas.width=image.width
    canvas.height=image.height
    canvas.getContext('2d').drawImage(image,0,0)
    stamp.value='相机快照 · '+new Date().toLocaleTimeString()
  }finally{image.close()}
}
async function request(op){
  if(busy.value)return
  action.value=op
  clear()
  if(op==='snapshot')clearPhoto()
  if(op==='check')checked.value='正在检测 WebRTC 地址…'
  try{
    const {target,source,key}=form
    if(op==='connect'){
      form.key=''
      badge.value='正在连接…'
      update(await rtc.connect({target,source,key}))
      op='status'
    }
    const response=await fetch(op==='check' ? '/check' : prefix+'/'+op,{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify(op==='check'?{target,source}:{}),
      signal:AbortSignal.any([lifetime.signal,AbortSignal.timeout(35000)])
    })
    if(!response.ok)throw Error((await response.json()).error||'请求失败，请刷新状态。')
    if(op==='snapshot')return await snapshot(response)
    if(op==='disconnect')rtc.close()
    const data=await response.json()
    if(op==='check'){
      checked.value=data.ip+' 已返回 WebRTC 握手响应，尚未认证。'
      form.target=data.ip
    }else update(data)
  }catch(error){
    checked.value=''
    if(op!=='snapshot'&&op!=='check'){
      update({})
      badge.value='状态待确认'
    }
    message.value=error.name==='TimeoutError'?'请求超时，请稍后刷新状态。':error.message
  }finally{action.value=''}
}
function prefill(){
  if(locked.value||form.key)return
  const ip=new URLSearchParams(location.hash.slice(1)).get('ip')
  if(!ip||!/^(?:10\.|172\.(?:1[6-9]|2\d|3[01])\.|192\.168\.)/.test(ip))return
  const parts=ip.split('.')
  if(parts.length!==4||parts.some(n=>!/^(?:0|[1-9]\d{0,2})$/.test(n)||Number(n)>255))return
  form.target=ip
  clear()
}
onMounted(()=>{
  window.addEventListener('hashchange',prefill,{signal:lifetime.signal})
  prefill()
  request('status')
})
onUnmounted(()=>lifetime.abort())
</script>

<template>
<component :is="standalone ? DeviceLayout : 'div'" :diagnostic="standalone || undefined">
<div id="diagnostics">
<section class="control-card" aria-labelledby="connection-title">
  <div class="section-head">
    <h2 id="connection-title">WebRTC · LocalSTA</h2>
    <span class="pill" id="connection" role="status" :data-state="connected ? 'online' : ''" v-text="badge"></span>
  </div>
  <p>电脑和 AS2 需连接到同一局域网。这里只读取姿态和相机快照，切换到真机控制前请先断开。</p>
  <form id="connect-form" @submit.prevent="request('connect')"  autocomplete="off">
    <label>机械狗 IP 或序列号
      <input id="target" :disabled="locked" v-model="form.target" @input="clear" required maxlength="64" spellcheck="false" placeholder="路由器中的设备地址或机身 SN">
    </label>
    <label>AES 密钥
      <input id="key" :disabled="locked" v-model="form.key" type="password" autocomplete="off" pattern="[0-9a-fA-F]{32}" placeholder="留空使用本机 .env">
    </label>
    <button type="button" id="check" :disabled="locked" @click="request('check')">检测地址</button>
    <button class="primary" id="connect" :disabled="locked">连接 AS2</button>
  </form>
  <p id="hint">检测地址无需密钥。连接时优先使用手填密钥，留空时读取本机 .env 中匹配该 IP 的密钥。</p>
  <div id="interface-field">
    <label>按序列号查找时使用的电脑网卡 IPv4
      <input id="source" :disabled="locked" v-model="form.source" @input="clear" maxlength="15" placeholder="留空使用系统默认路由">
    </label>
  </div>
  <p id="checked" v-text="checked" role="status"></p>
  <details>
    <summary>如何找到设备地址和密钥？</summary>
    <p>查看路由器的在线设备列表，填写 AS2 在当前局域网的 IPv4 地址。也可填写机身序列号，SDK 会在局域网内查找该设备。</p>
    <p>如果没有密钥，在项目目录打开 PowerShell，使用下方命令。将邮箱和序列号替换为自己的信息，按提示输入密码。此第三方 SDK 会向宇树云登录并查询绑定设备的密钥。国际区账号将 cn 改成 global。</p>
    <code>.\.venv-webrtc\Scripts\unitree-fetch-aes-key.exe --device-type As2 --region cn --email "绑定邮箱" --sn "设备序列号" --quiet</code>
  </details>
  <p role="alert" id="message" v-text="message"></p>
</section>
<section class="control-card" aria-labelledby="state-title">
  <div class="section-head">
    <h2 id="state-title">真机状态</h2>
    <div class="control-header-actions">
      <button id="refresh" :disabled="busy" @click="request('status')">刷新状态</button>
      <button id="disconnect" :disabled="busy || !connected" @click="request('disconnect')">断开连接</button>
    </div>
  </div>
  <dl class="device-status">
    <div><dt>设备 IP</dt><dd id="ip" v-text="state.ip || '—'"></dd></div>
    <div><dt>运动状态</dt><dd id="mode" v-text="state.mode ? state.mode + ' · FSM ' + state.fsm : '—'"></dd></div>
    <div><dt>上次查询</dt><dd id="time" v-text="time"></dd></div>
  </dl>
  <button id="snapshot" :disabled="busy || !connected" @click="request('snapshot')">获取前置相机快照</button>
  <p id="stamp" :hidden="!stamp" v-text="stamp"></p>
  <canvas id="photo" ref="photo" :hidden="!stamp"></canvas>
</section>
</div>
</component>
</template>
