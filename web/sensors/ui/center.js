import {tool,el,text as txt,sensorRequest} from '/workspace.js'
import {capture,browserPreview} from './capture.js'
import {taskView} from './task.js'
import {lidar} from './scene.js'
import {body,jointName} from './twin.js'
const fmt=(x,d=2)=>Number.isFinite(x)?x.toFixed(d):'—'
const num=x=>Number.isFinite(x)?x.toLocaleString('en-US'):'—'
const replay=new URLSearchParams(location.search).getAll('replay').find(Boolean)
const {h,render,Fragment,shallowRef,shallowReactive,computed,watch,watchEffect,onScopeDispose}=Vue
const scope=Vue.effectScope()
window.addEventListener('pagehide',event=>{if(!event.persisted)scope.stop()})
const desk=replay?null:scope.run(capture)
const tasks=replay?null:scope.run(()=>taskView(el))
let playback
if(replay){
  const template=el('playbackTemplate')
  template.replaceWith(template.content)
  try{
    playback=await import('./replay.js')
    playback.setupPlayback({el,browser})
  }catch(error){
    txt('note',error.message)
    txt('elapsed','无法预览')
  }
}
const zoom=document.createElement('div')
zoom.className='stage-zoom'
for(const [key,id,label] of [['plus','zoomIn','放大'],['minus','zoomOut','缩小'],['reset','reset','复位']]){
  const button=tool(key,label+(replay||key==='reset'?'':'点云'))
  button.id=id
  zoom.append(button)
}
el(replay?'playScene':'cloud').append(zoom)
let preview,cloud,model
function initCloud(){
  try{cloud=lidar()}catch{txt('cloudMsg','WebGL 暂不可用')}
}
if(!replay){
  initCloud()
  try{model=body()}catch{txt('robotMsg','WebGL 暂不可用')}
}
const snapshot=shallowRef({rows:[]})
const filters=shallowReactive({open:'',search:'',supported:true,category:''})
const ui=shallowReactive({command:'',notice:'',source:el('source')?.value})
let seen=0,inflight=false,revision=0,latestCloud,polling=false
const imu=[],track=[]
let drawnTopic='',drawnAt=0
let lastMotion=0,lastPos=0,rtt
const valid=v=>Array.isArray(v)&&v.every(Number.isFinite)
function clearCloud(message='等待真实 PointCloud2'){
  if(latestCloud)revision++
  latestCloud=null;seen=0
  drawnTopic='';drawnAt=0
  el('cloud').classList.remove('paused')
  cloud?.(null);txt('cloudInfo','')
  txt('cloudMsg',cloud?message:'WebGL 暂不可用')
}
async function refreshCloud(){
  if(inflight||!latestCloud||!cloud||desk&&!desk.visible('cloud'))return
  if(replay&&seen===latestCloud.frames)return
  inflight=true
  const token=revision,path=replay?latestCloud.url:'./cloud?seen='+seen
  try{
    const res=await fetch(path+'&raw='+el('density').selectedIndex,{signal:AbortSignal.timeout(2000)})
    if(res.status===304||token!==revision||(replay&&path!==latestCloud?.url))return
    if(res.status!==200) {if(replay)clearCloud('本地点云暂时不可用');else pauseCloud();return}
    const values=new Float32Array(await res.arrayBuffer()),cols=Number(res.headers.get('X-Columns'))
    if(token!==revision || !latestCloud || ![3,4].includes(cols) || (replay&&path!==latestCloud.url))return
    seen=Number(res.headers.get('X-Sequence'))
    if(replay)el('cloud').dataset.frame=String(seen)
    el('color').options[1].disabled=cols!==4
    if(cols!==4)el('color').selectedIndex=0
    cloud(values,cols)
    drawnAt=performance.now();drawnTopic=res.headers.get('X-Topic')
    el('cloud').classList.remove('paused')
    txt('cloudMsg','')
    txt('cloudInfo',num(values.length/cols)+' / '+num(Number(res.headers.get('X-Valid-Points')))+' pts · '+(latestCloud.frame||'无坐标系'))
  }catch{
    if(token===revision&&(!replay||path===latestCloud?.url))clearCloud('点云读取中断')
  }finally{
    inflight=false
    if(replay&&latestCloud&&(token!==revision||path!==latestCloud.url))refreshCloud()
  }
}
function pauseCloud(){
  const age=(performance.now()-drawnAt)/1000
  const state=snapshot.value
  const present=state.rows.some(r=>r.topic===drawnTopic&&r.selected&&r.present&&r.frames)
  if(!drawnTopic||!['waiting','live'].includes(state.status)||!present||age>3){
    clearCloud(state.source?'等待有效点云':'点云未连接')
    return
  }
  if(latestCloud)revision++
  latestCloud=null;seen=0
  el('cloud').classList.add('paused')
  txt('cloudMsg','等待新点云 · 上一帧非实时 · '+fmt(age,1)+' 秒前显示')
}
el('density').onchange=()=>{seen=0;revision++;refreshCloud()}
function chart(id,items,xy){
  const canvas=el(id),ctx=canvas.getContext('2d'),w=canvas.width,h=canvas.height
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
const cell=value=>h('td',value==null?'':String(value))
function table(id,rows){
  render(h(Fragment,rows),el(id))
}
function displayRobot(find){
  const sport=find('rt/sportmodestate','rt/lf/sportmodestate'),low=find('rt/lowstate','rt/lf/lowstate','rt/lowstate_raw')
  const primary=[low,sport].find(r=>{
    const q=r?.sample?.imu_state?.quaternion
    return valid(q)&&q.length===4&&Math.abs(Math.hypot(...q)-1)<.06
  })
  const values=primary?.sample.imu_state
  txt('orientation',values?'四元数 wxyz　'+values.quaternion.map(x=>fmt(x,3)).join(' / ')+'\n角速度 rad/s　'+(values.gyroscope||[]).map(x=>fmt(x,3)).join(' / '):'四元数、角速度未收到')
  const motors=low?.sample?.motor_state
  if(desk?.visible('robot'))model?.(values?.quaternion,motors)
  const mode=sport?.sample?.mode
  txt('mode',mode===0?'PASSIVE':mode===3?'NORMAL_WALK':mode===undefined?'FSM —':'FSM '+mode)
  const angles=values?.rpy
  txt('angles', ['横滚','俯仰','偏航'].map((x,i)=>x+' '+(valid(angles)?fmt(angles[i]*180/Math.PI)+'°':'—')).join('　'))
  const a=values?.accelerometer
  if(!valid(a)||!a.some(Boolean)){imu.length=0;lastMotion=0}
  else if(primary.frames!==lastMotion){imu.push(a);if(imu.length>135)imu.shift();lastMotion=primary.frames}
  chart('imu',imu,false)
  txt('imuSource',imu.length?primary.topic+' · '+a.map(x=>fmt(x)).join(' / '):'等待机身 IMU')
  const pos=sport?.sample?.position
  if(!valid(pos)||!sport?.sample?.imu_state?.quaternion?.some(Boolean)){track.length=0;lastPos=0}
  else if(sport.frames!==lastPos){track.push(pos.slice(0,2));if(track.length>900)track.shift();lastPos=sport.frames}
  chart('odom',track,true)
  txt('odomSource',track.length?'XYZ (m)　'+pos.map(v=>fmt(v,3)).join(' / '):'坐标不可用')
  txt('jointSource',motors?'LowState':'无关节数据')
  const headings=['关节','角度 rad','速度 rad/s','加速度','力矩 N·m','温度 °C','状态']
  const rows=(motors||[]).slice(0,12).map((m,i)=>h('tr',{key:i},[
    i+'　'+jointName(i),fmt(m.q,3),fmt(m.dq,3),fmt(m.ddq),fmt(m.tau_est),
    Array.isArray(m.temperature)?m.temperature.join(' / '):m.temperature,m.motorstate??'—'
  ].map(cell)))
  render(h('table',[h('tbody',[h('tr',headings.map(s=>h('th',s))),...rows])]),el('joints'))
  const b=find('rt/lf/bmsstate')?.sample,mb=find('rt/lf/mainboardstate')?.sample
  txt('battery',Number.isFinite(b?.soc)?b.soc+'%':'—')
  txt('device',[
    b?'BMS　'+fmt(b.bmsvoltage?.[0]/1000)+' V　'+fmt(b.current/1000)+' A　SOH '+(b.soh??'—')+'%':'BMS　未收到',
    Array.isArray(b?.temperature)?'电池温度　'+b.temperature.slice(0,4).join(' / ')+' °C':'',
    Array.isArray(mb?.temperature)?'主板温度　'+mb.temperature.slice(0,2).join(' / ')+' °C':'主板　未收到',
  ].filter(Boolean).join('\n'))
}
function quality(){
  const a=snapshot.value
  if(!replay){
    const checks=Object.entries(a.checks||{}).map(([name,reason])=>
      (reason?'× ':'✓ ')+name+'　'+(reason||'正常'))
    txt('checks',[a.error,...checks].filter(Boolean).join('\n'))
    txt('settings',JSON.stringify(a.settings||{},null,2))
  }
  const elapsed=(a.uptime||0)+' s'
  txt('runtime',a.status==='live'?'接收中　会话 '+elapsed:
    a.status==='waiting'?'等待数据':a.status==='connecting'?'连接中':'未连接')
  txt('health',a.source?['网卡接收 '+fmt(a.net,1)+' Mbps','采集进程 CPU '+fmt(a.cpu,1)+'%','内存 '+fmt(a.memory,1)+' MiB','系统内存 '+fmt(a.host_ram,1)+'%','接收队列溢出 '+(a.overflow??'—'),'点云主动暂停 '+(a.rows.find(r=>r.preview_pauses!=null)?.preview_pauses??'—')+' 次','录制丢弃 '+(a.record?.dropped||0)].join('　·　'):'暂无实时统计')
  table('quality',a.rows.filter(r=>r.selected).map(r=>h('tr',{key:r.topic},[
    r.topic,fmt(r.hz),fmt(r.mean_interval_ms),fmt(r.p95_ms),fmt(r.p99_ms),fmt(r.max_gap_ms),
    (r.backwards??'—')+' / '+(r.duplicates??'—'),r.gaps_over_2500ms??'—',r.errors??'—'
  ].map(cell))))
}
function category(t){
  return t.includes('utlidar')?'雷达':/lowstate|sportmode|imu|joint/.test(t)?'机身':/board|bms|uwb/.test(t)?'设备':t.includes('video')?'视频':'其他'
}
const filtered=computed(()=>snapshot.value.rows.filter(r=>
  (!filters.category||category(r.topic)===filters.category)&&(!filters.supported||r.supported)&&
  (r.topic+' '+r.type).toLowerCase().includes(filters.search)
).sort((a,b)=>Number(b.selected)-Number(a.selected)||a.topic.localeCompare(b.topic)))

function topicRows(r){
  const status=r.error||(!r.present?'发布已离线':!r.supported?'仅发现':!r.selected?'未订阅':r.fresh?
    (r.issues?.length?'字段异常':'实时'):r.frames?'中断':'等待首帧')
  const kind=r.selected?(r.fresh&&!r.issues?.length?'good':'bad'):''
  const open=filters.open===r.topic
  const row=h('tr',{key:r.topic,'data-name':r.topic,onClick:()=>{filters.open=open?'':r.topic}},[
    h('td',[h('input',{type:'checkbox','aria-label':r.topic,checked:r.selected,disabled:!!replay||!r.supported,
      onClick:e=>e.stopPropagation(),onChange:e=>send('select',{topic:r.topic,enabled:e.target.checked})})]),
    h('td',[r.topic,h('small',r.type)]),
    cell(r.publishers.join(', ')||(r.visible===false?'未发现':r.origin.join(', '))),
    h('td',{class:replay?'recorded':kind},replay?'本地回放':status),
    ...[fmt(r.hz),fmt(r.mbps,3),fmt(r.interval_ms),num(r.frames),fmt(r.mean_hz),num(r.last_size),
      r.last_wall?new Date(r.last_wall*1000).toLocaleTimeString('zh-CN'):'—'].map(cell)
  ])
  if(!open)return [row]
  const detail=JSON.stringify({来源:r.origin,订阅键:r.key,发布者可见:r.visible??'未知',坐标系:r.frame,时间戳:r.stamp_kind,最近设备时间:r.stamp_last,本机收到距今_ms:r.age_ms,
        最长间隔_ms:r.max_gap_ms,时戳回退:r.backwards,重复时戳:r.duplicates,时钟同步延迟_ms:r.latency_ms??'无可验证时基',
        相对积压_ms:r.relative_lag_ms,最大积压_ms:r.peak_lag_ms,主动暂停点云次数:r.preview_pauses,
        时间戳周期_ms:r.stamp_period_ms,估算跳过周期数含主动暂停:r.estimated_skips,
        估计遗漏tick:r.estimated_missing_ticks??'未测量',tick步长:r.tick_step,解码失败:r.errors,
        异常:r.issues,消息:r.fresh||replay?r.sample:null,QoS:r.qos},null,2)
  return [row,h('tr',{key:'detail:'+r.topic},[h('td',{colspan:11},[h('pre',detail)])])]
}
function browser(){
  table('rows',filtered.value.flatMap(topicRows))
}

const selected=shallowRef([])
const candidates=computed(()=>{
  const {rows,record}=snapshot.value
  return rows.filter(r=>r.recordable&&r.selected&&(record?.recording?r.frames:r.fresh)).map(r=>r.topic).sort()
})
function recordTopics(){
  const rec=snapshot.value.record||{}
  const captions={cloud_livox_mid360:'雷达点云',imu_livox_mid360:'雷达 IMU',lowstate:'底层状态',sportmodestate:'运动状态'}
  table('recTopics',candidates.value.map(t=>{
    const label=captions[t.split('/').pop()]
    return h('label',{key:t,title:t},[
      h('input',{type:'checkbox',value:t,'aria-label':t,disabled:!!rec.recording,checked:selected.value.includes(t),
        onChange:e=>{selected.value=e.target.checked?[...selected.value,t]:selected.value.filter(k=>k!==t)}}),
      label?label+(t.includes('/lf/')?' · 低频':''):t
    ])
  }))
  el('record').disabled=!!ui.command||!!rec.recording||!selected.value.length
}
function display(){
  const state=snapshot.value,busy=!!ui.command
  const connected=!!state.source
  const active=state.rows.filter(r=>r.fresh),missing=state.rows.filter(r=>r.selected&&r.frames&&!r.fresh)
  const find=(...topics)=>topics.map(t=>active.find(r=>r.topic===t&&r.sample)).find(Boolean)
  const sources=[...new Set(active.flatMap(r=>r.origin).map(s=>s.replace(/^tcp\//,'').split(':')[0]))]
  txt('origin',connected?[state.interface,state.ip,state.domain!=null?'域 '+state.domain:null,
      sources.length?'来源 '+sources.join(' / '):'等待传感器','本机查询 '+fmt(rtt,0)+' ms'].filter(Boolean).join('　·　'):'')
  const link=({live:'接收中',waiting:'等待数据',offline:'未连接',connecting:'连接中'})[state.status]
  txt('note',ui.notice||state.error||(missing.length?'中断 '+missing.map(r=>r.topic).join(' · '):''))
  txt('link',link)
  el('link').className=state.status
  if(state.sources)for(const opt of el('source').options){
    opt.disabled=!state.sources.includes(opt.value)
    if(opt.disabled&&opt.value!=='replay'&&!opt.textContent.includes('未配置'))opt.textContent+=' · 未配置'
  }
  if(connected)el('source').value=state.source
  else if(el('source').selectedOptions[0]?.disabled)el('source').value=state.sources?.[0]||''
  el('source').disabled=busy||connected
  txt('connect',ui.command==='start'?'连接中':ui.command==='stop'?'断开中':connected?'断开':'连接')
  el('connect').classList.toggle('on',connected)
  txt('alarm',missing.length);el('alarm').className=missing.length?'bad':''
  if(preview&&state.source!=='rtc'){
    preview.close()
    preview=null
  }
  preview?.update(state.rows)
  el('video').hidden=!(preview&&desk.visible('camera')&&find('webrtc/video'))
  const pc=active.find(r=>r.sample?.valid_points)
  if(pc){
    if(drawnTopic&&drawnTopic!==pc.topic)clearCloud()
    latestCloud=pc;refreshCloud()
  }else pauseCloud()
  txt('cloudTopic',pc?fmt(pc.last_size/1048576)+' MiB · '+fmt(pc.mbps,1)+' Mbps · 积压 '+fmt(pc.relative_lag_ms,0)+' ms':'')
  displayRobot(find)
  const dialog=el('inspector')
  if(dialog.open){
    quality()
    if(dialog.dataset.content==='channels')browser()
  }
  const rec=state.record||{}
  if(rec.dataset){
    txt('recStatus',fmt(rec.seconds,1)+' s · '+num(rec.written)+' 条 · '+fmt(rec.bytes/1048576,1)+' / '+fmt(rec.limit/1048576,1)+' MiB'+(rec.dropped?' · 丢弃 '+rec.dropped:'')+(rec.error?' · '+rec.error:''))
    txt('datasets',rec.dataset+' · '+fmt(rec.disk_bytes/1048576,1)+' MiB')
    el('recordDetails').querySelector('a').hidden=!!rec.recording
    el('recordDetails').querySelector('a').href='./?replay='+encodeURIComponent(rec.dataset)
  }
  desk.update(state,active,pc,busy)
}
let generation=0
async function send(cmd,data={}){
  if(ui.command||replay)return
  ui.command=cmd;generation++;ui.notice=''
  if(cmd==='stop'){
    revision++
    const {settings,sources}=snapshot.value
    snapshot.value={status:'offline',source:'',rows:[],settings,sources}
  }
  try{
    if(cmd==='start'&&data.source==='rtc'){
      preview=await browserPreview()
      data.owner=preview.owner
    }
    snapshot.value=await sensorRequest('./'+cmd,data,12000)
    if(['start','stop','select'].includes(cmd)){revision++;seen=0}
  }catch(e){ui.notice=e.message}
  finally{ui.command=''}
}
async function poll(){
  if(polling||ui.command)return
  polling=true
  const saved=generation
  try{
    const begin=performance.now()
    if(preview&&!window.as2RTC.connected)throw Error('浏览器 WebRTC 已断开')
    const data=await sensorRequest(preview?'./rtc':'./state',preview?.batch(),1300)
    if(saved===generation){
      snapshot.value=data
      rtt=performance.now()-begin
      if(data.browserPending&&!preview&&!ui.notice){
        try{preview=await browserPreview()}catch(e){ui.notice=e.message}
      }
    }
  }catch(e){
    if(saved===generation)snapshot.value={status:'offline',error:e.message||'本机采集服务未响应',rows:[]}
  }finally{polling=false}
}
el('search').oninput=e=>{filters.search=e.target.value.toLowerCase()}
el('only').onchange=e=>{filters.supported=e.target.checked}
el('category').onchange=e=>{filters.category=e.target.value}
scope.run(()=>{
  watch(filters,browser)
  if(replay){
    playback?.start(replay,{
      el,txt,fmt,num,
      setup(rows){
        initCloud()
        snapshot.value={rows}
        quality()
      },
      draw(pc){
        if(pc?.frames){
          latestCloud=pc
          refreshCloud()
        }else if(latestCloud||!drawnAt){
          clearCloud('片段尚未到第一帧点云')
        }
        if(el('replayDiagnostics')?.open)browser()
      },
      browser
    })
  }else{
    el('inspector').addEventListener('beforetoggle',event=>{
      if(event.newState==='open'){quality();browser()}
    })
    el('source').onchange=e=>{ui.source=e.target.value}
    el('connect').onclick=()=>snapshot.value.source?send('stop'):send('start',{source:el('source').value})
    el('record').onclick=()=>send('record',{topics:selected.value})
    el('finish').onclick=()=>send('finish')
    watch(candidates,(topics,previous)=>{
      const rec=snapshot.value.record
      const chosen=rec?.recording?rec.topics:previous?.length?selected.value:topics
      selected.value=topics.filter(topic=>chosen.includes(topic))
    })
    watchEffect(recordTopics)
    watch(snapshot,tasks)
    watch([snapshot,ui],display)
    const timer=setInterval(poll,350)
    // The RTC preview owns pagehide so it can send its stop beacon before releasing media.
    onScopeDispose(()=>clearInterval(timer))
    poll()
  }
})
