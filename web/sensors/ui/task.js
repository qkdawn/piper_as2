import {sensorRequest} from '/workspace.js'

export function taskView(el){
  const labels={offline:'未连接',idle:'就绪',starting:'正在启动',recording:'采集中',closing:'正在封包',
    processing:'FAST-LIO 建图中',ready:'等待同步',syncing:'同步中',retry:'同步暂停',synced:'已同步',failed:'采集异常'}
  const {shallowReactive, computed, watchEffect, watch, nextTick} = Vue
  const ui=shallowReactive({opening:false, browser:false, mode:null, live:false, pending:'', task:{}, error:''})
  const busy=computed(()=>!!ui.pending&&ui.pending!=='status')
  const active=computed(()=>['starting','recording','closing','processing','syncing'].includes(ui.task.phase))
  const canStart=computed(()=>['idle','synced','failed'].includes(ui.task.phase)&&!ui.live&&!busy.value)
  const size=n=>n==null?'—':(n/1048576).toFixed(1)+' MiB'
  watchEffect(()=>{
    const {mode,live,opening}=ui
    el('captureMode').hidden=mode===null
    el('taskDesk').hidden=!mode
    el('recordingPanel').hidden=el('previewHead').hidden=mode
    el('taskMode').disabled=live
    el('taskMode').title=live?'请先断开实时预览':''
    el('taskMode').setAttribute('aria-pressed',String(mode))
    el('previewMode').setAttribute('aria-pressed',String(!mode))
    el('previewMode').disabled=opening
  })
  const waiting=computed(()=>ui.task.phase==='offline'&&ui.task.error?.includes('Orin'))
  const phaseLabel=computed(()=>busy.value?'正在确认':waiting.value?'真机已连接 · Orin 未响应':labels[ui.task.phase]||'未连接')
  const note=computed(()=>{
    const {phase,limit,error,warning}=ui.task
    return ui.error||error||warning||(
      phase==='synced'?'地图校验通过，已保存到数据中心。':
      phase==='syncing'?'正在无线同步点云，校验通过后自动入库。':
      phase==='processing'?'Orin 正在处理点云与 IMU，原始数据保留在机载端。':
      '最长采集 '+(limit||120)+' 秒，停止后自动建图并同步点云。')
  })
  const info=computed(()=>{
    const {job,seconds,frames,imu,received}=ui.task
    return [job?'任务 '+job:'',seconds>0?'平均点云 '+(frames/seconds).toFixed(1)+' Hz · IMU '+(imu/seconds).toFixed(1)+' Hz':'',
      received!=null?'已传输 '+size(received):''].filter(Boolean).join(' · ')
  })
  const showLink=computed(()=>location.pathname==='/sensors/'&&(ui.browser||(ui.task.phase==='offline'&&!waiting.value&&!ui.live)))
  async function connect(){
    if(ui.opening||busy.value)return
    if(window.as2RTC.connected){
      window.as2RTC.close()
      ui.browser=false
      return
    }
    ui.opening=true
    ui.error='正在建立浏览器无线会话…'
    try{
      await window.as2RTC.connect({})
      ui.error=''
      await send('status')
    }catch(e){ui.error=e.message}
    finally{ui.opening=false}
  }
  let revision=0
  async function send(action){
    if(busy.value||action==='status'&&ui.pending)return
    const token=++revision
    ui.pending=action
    if(action!=='status')ui.error=''
    try{
      const data=await sensorRequest('./slam',{action},5000)
      if(token!==revision)return
      if(ui.task.phase!==data.phase)ui.error=''
      ui.task=data
    }catch(e){
      if(token!==revision)return
      if(action==='status')ui.task={phase:'offline',error:e.message}
      else ui.error=e.message
    }finally{if(token===revision){ui.pending='';ui.browser=!!window.as2RTC?.connected}}
  }
  el('taskMode').onclick=()=>{ui.mode=true}
  el('previewMode').onclick=()=>{ui.mode=false;nextTick(()=>window.dispatchEvent(new Event('resize')))}
  const dashboard=el('recordingPanel').dataset.dashboard
  const app=Vue.createApp({render:AS2Views.captureTask,setup:()=>({
    ...Vue.toRefs(ui),dashboard,phaseLabel,note,info,waiting,showLink,size,send,connect,busy,active,canStart
  })})
  app.mount(el('taskDesk'))
  Vue.onScopeDispose(()=>app.unmount())
  watch(()=>ui.mode,(mode,_,cleanup)=>{
    if(!mode)return
    const poll=()=>{if(!ui.opening)send('status')}
    poll()
    const timer=setInterval(poll,1200)
    cleanup(()=>clearInterval(timer))
  })
  return state=>{
    ui.live=!!state.source
    if(ui.mode===null||ui.live)ui.mode=!ui.live
  }
}
