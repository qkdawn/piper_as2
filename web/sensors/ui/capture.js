import {icon,tool,el,text} from '/workspace.js'

const q=s=>document.querySelector(s)
const reading=(value,unit)=>Number.isFinite(value)?value.toFixed(1)+' '+unit:'—'

export function capture(){
  const desk=el('captureDesk'),dialog=el('inspector')
  const toolbar=q('.capture-tools'),views=toolbar.querySelectorAll('[data-view]')
  const options=el('cloudOptions')
  const point=el('cloud'),camera=el('cameraPane'),robot=el('twin')
  const panes={cloud:point,camera,robot}
  const source=el('source')
  const enlarge=tool('expand','放大画面',()=>{
    const on=desk.classList.toggle('max-stage')
    enlarge.title=on?'退出放大':'放大画面'
    enlarge.setAttribute('aria-label',enlarge.title)
    enlarge.setAttribute('aria-pressed',String(on))
    enlarge.innerHTML=icon(on?'close':'expand')
  })
  toolbar.append(enlarge)
  document.addEventListener('keydown',e=>{
    if(e.key==='Escape'&&!dialog.open&&desk.classList.contains('max-stage'))enlarge.click()
  })
  function view(key){
    for(const [name,pane] of Object.entries(panes))pane.hidden=key!==name
    for(const button of views)button.setAttribute('aria-pressed',String(button.dataset.view===key))
    options.hidden=key!=='cloud'
    desk.dataset.view=key
    if(key!=='camera')el('video').hidden=true
  }
  for(const button of views){
    button.onclick=()=>view(button.dataset.view)
    button.insertAdjacentHTML('afterbegin',icon({cloud:'scan',camera:'cam',robot:'dog'}[button.dataset.view],16))
  }
  view('cloud')
  source.addEventListener('change',()=>{
    if(source.value==='rtc')view('camera')
    else if(!camera.hidden)view('cloud')
  })
  const title=el('inspectTitle')
  title.after(tool('close','关闭',()=>dialog.close()))
  function inspect(key,label){
    text('inspectTitle',label)
    for(const name of ['channels','telemetry','connectionInfo'])el(name).hidden=name!==key
    dialog.dataset.content=key
    dialog.showModal()
  }
  el('openSettings').onclick=()=>inspect('connectionInfo','连接详情')
  for(const button of desk.querySelectorAll('[data-inspect]')){
    button.onclick=()=>inspect(button.dataset.inspect==='topics'?'channels':'telemetry',button.textContent)
    button.insertAdjacentHTML('beforeend',icon('next',15))
  }
  for(const node of desk.querySelectorAll('[data-icon]'))node.insertAdjacentHTML('afterbegin',icon(node.dataset.icon,17))
  q('#inspections a').insertAdjacentHTML('beforeend',icon('next',15))
  desk.hidden=false

  function recordButtons(recording,busy){
    el('record').hidden=recording
    el('record').disabled=busy||recording||!q('#recTopics input:checked')
    el('finish').hidden=!recording
    el('finish').disabled=busy||!recording
  }
  el('recTopics').onchange=()=>recordButtons(false,el('connect').disabled)
  return {
    visible:key=>desk.dataset.view===key&&!document.hidden,
    update(state,active,pc,busy){
      const rec=state.record||{},recording=!!rec.recording
      if(!desk.dataset.ready&&state.sources){
        desk.dataset.ready='1'
        if(state.source==='rtc')view('camera')
      }
      const imu=active.find(r=>r.topic.includes('lidar')&&r.topic.includes('imu'))||
        active.find(r=>r.sample?.imu_state?.accelerometer)
      text('cloudHz',reading(pc?.hz,'Hz'))
      text('imuHz',reading(imu?.hz,'Hz'))
      el('imuHz').title=imu?.topic||''
      text('liveCount',active.length+' / '+state.rows.length)
      text('loadRate',active.length?reading(active.reduce((n,r)=>n+r.mbps,0),'Mbps'):'—')
      text('storage',Number.isFinite(rec.free)?'可用 '+reading(rec.free/1073741824,'GiB'):'')
      text('streamLabel',source.selectedOptions[0]?.textContent||'AS2')
      text('cameraMsg',source.value!=='rtc'?'前置相机需 WebRTC':state.source?'等待视频':'相机未连接')
      text('recordState',recording?'录制中 · '+reading(rec.seconds,'s'):rec.dataset?'录制已结束':'未录制')
      el('recordState').classList.toggle('active',recording)
      el('recordDetails').hidden=!rec.dataset
      el('inspections').querySelector('a').title=rec.dataset||'本地录包与地图'
      el('recStatus').hidden=!rec.dataset&&!rec.error
      if(rec.error&&!rec.dataset)text('recStatus',rec.error)
      el('connect').disabled=busy||recording||(!state.source&&(!source.value||source.selectedOptions[0]?.disabled))
      recordButtons(recording,busy)
    }
  }
}

export async function browserPreview(){
  const rtc=window.as2RTC
  if(!rtc)throw Error('请在工作台 http://127.0.0.1:8765/sensors/ 使用 WebRTC 预览')
  const shared=rtc.connected
  if(!shared)await rtc.connect({})
  const owner=crypto.randomUUID(),subs=new Map(),frames=[],video=el('picture')
  const media='webrtc/video',session=rtc.stream
  function leave(){
    release()
    navigator.sendBeacon('./stop',new Blob([JSON.stringify({owner})],{type:'application/json'}))
  }
  function release(){
    window.removeEventListener('pagehide',leave)
    for(const off of subs.values())off()
    subs.clear()
  }
  window.addEventListener('pagehide',leave)
  function push(topic,data){
    if(frames.length>=64)frames.shift()
    frames.push([topic,performance.now(),data])
  }
  function camera(){
    let last=video.webkitVideoDecodedByteCount||0,id
    const stream=()=>video.srcObject=rtc.stream
    function sample(now,{width,height,mediaTime}){
      const total=video.webkitVideoDecodedByteCount||0
      push(media,{width,height,mediaTime,bytes:Math.max(0,total-last)})
      last=total
      id=video.requestVideoFrameCallback(sample)
    }
    rtc.video(true)
    stream()
    window.addEventListener('as2stream',stream)
    id=video.requestVideoFrameCallback(sample)
    return ()=>{
      window.removeEventListener('as2stream',stream)
      video.cancelVideoFrameCallback(id)
      video.srcObject=null
      if(rtc.stream===session)rtc.video(false)
    }
  }
  return {
    owner,
    update(rows){
      for(const {topic,selected} of rows){
        if(selected&&!subs.has(topic)){
          subs.set(topic,topic===media?camera():rtc.subscribe(topic,frame=>push(topic,frame.data)))
        }else if(!selected&&subs.has(topic)){
          subs.get(topic)()
          subs.delete(topic)
        }
      }
    },
    batch(){
      const now=performance.now()
      return JSON.stringify({owner,frames:frames.splice(0).filter(([,t])=>now-t<=2000)
        .map(([topic,t,data])=>[topic,now-t,data])})
    },
    close(){
      release()
      if(!shared&&rtc.stream===session)rtc.close()
    }
  }
}
