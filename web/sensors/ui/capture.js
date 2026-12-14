import {icon,tool} from '/workspace.js'

const el=id=>document.getElementById(id)
const q=s=>document.querySelector(s)
const text=(id,value)=>{el(id).textContent=value}
const reading=(value,unit)=>Number.isFinite(value)?value.toFixed(1)+' '+unit:'—'

export function capture(){
  const desk=el('captureDesk'),stage=el('captureStage'),dialog=el('inspector')
  const toolbar=q('.capture-tools'),views=toolbar.querySelectorAll('[data-view]')
  const options=el('cloudOptions')
  const point=el('cloud'),camera=el('cameraPane'),robot=el('twin')
  const panes={cloud:point,camera,robot}
  const source=el('source')
  el('captureSource').append(source,el('body-option'))
  options.append(el('color'),el('density'))
  stage.append(point,robot)
  camera.append(el('video'))
  const zoom=document.createElement('div')
  zoom.className='stage-zoom'
  for(const [key,title,id] of [['plus','放大点云','zoomIn'],['minus','缩小点云','zoomOut'],['reset','复位','reset']]){
    const btn=el(id)||tool(key,title)
    btn.id=id
    btn.title=title
    btn.setAttribute('aria-label',title)
    btn.className='ws-tool'
    btn.innerHTML=icon(key)
    zoom.append(btn)
  }
  point.append(zoom)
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
  el('body-only').addEventListener('change',()=>view(el('body-only').checked?'robot':'cloud'))
  el('recordChoices').append(el('recTopics'))
  el('recordActions').append(el('record'),el('finish'))
  el('recordInfo').append(el('recStatus'),el('recordDetails'))
  el('channels').append(q('.quality'),q('.browser'))
  const interrupted=document.createElement('span')
  interrupted.append('更新中断 ',el('alarm'))
  q('.quality .bar').append(interrupted)
  const battery=document.createElement('small')
  battery.append('电量 ',el('battery'))
  el('deviceTitle').after(battery)
  el('telemetry').append(el('imuPanel'),q('.orientation'),q('.grid.lower'))
  el('connectionInfo').append(el('origin'),el('settings'),el('cloudTopic'))
  el('streamInfo').append(el('note'))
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
        else if(state.body_only)view('robot')
      }
      const imu=active.find(r=>r.topic.includes('lidar')&&r.topic.includes('imu'))||
        active.find(r=>r.sample?.imu_state?.accelerometer)
      text('cloudHz',reading(pc?.hz,'Hz'))
      text('imuHz',reading(imu?.hz,'Hz'))
      el('imuHz').title=imu?.topic||''
      text('liveCount',el('topics').textContent)
      text('loadRate',active.length?reading(active.reduce((n,r)=>n+r.mbps,0),'Mbps'):'—')
      text('storage',Number.isFinite(rec.free)?'可用 '+reading(rec.free/1073741824,'GiB'):'')
      text('streamLabel',source.selectedOptions[0]?.textContent||'AS2')
      text('cameraMsg',source.value!=='rtc'?'前置相机需 WebRTC':state.source?'等待视频':'相机未连接')
      text('recordState',recording?'录制中 · '+reading(rec.seconds,'s'):rec.dataset?'录制已结束':'未录制')
      el('recordState').classList.toggle('active',recording)
      el('recordDetails').hidden=!rec.dataset
      el('recStatus').hidden=!rec.dataset&&!rec.error
      if(rec.error&&!rec.dataset)text('recStatus',rec.error)
      el('connect').disabled=busy||state.onboard||recording||(!state.source&&(!source.value||source.selectedOptions[0]?.disabled))
      recordButtons(recording,busy||!!state.mapping)
      if(state.onboard)text('recordState','机载录制任务进行中')
      if(state.mapping){
        el('connect').disabled=true
        text('recordState','建图录制中 · '+reading(rec.seconds,'s'))
      }
    }
  }
}
