export function taskView(el){
  const labels={offline:'未连接',idle:'就绪',starting:'正在启动',recording:'采集中',closing:'正在封包',
    processing:'FAST-LIO 建图中',ready:'等待同步',syncing:'同步中',retry:'同步暂停',synced:'已同步',failed:'采集异常'}
  let opening=false
  const direct=el('browserLink')
  let next=0,mode,task={},busy=false,error='',live=false
  const text=(id,value)=>el(id).textContent=value
  const size=n=>n==null?'—':(n/1048576).toFixed(1)+' MiB'
  function render(){
    const {phase,seconds,limit,frames,imu,received}=task
    const active=['starting','recording','closing','processing','syncing'].includes(phase)
    const canStart=['idle','synced','failed'].includes(phase)
    el('taskDesk').hidden=!mode
    el('recordingPanel').hidden=el('previewHead').hidden=mode
    el('taskMode').disabled=live
    el('taskMode').title=live?'请先断开实时预览':''
    el('taskMode').setAttribute('aria-pressed',String(mode))
    el('previewMode').setAttribute('aria-pressed',String(!mode))
    const waiting=phase==='offline'&&task.error?.includes('Orin')
    const browser=window.as2RTC?.connected
    direct.hidden=location.pathname!=='/sensors/'||(!browser&&(phase!=='offline'||waiting||live))
    direct.textContent=browser?'断开浏览器连接':'浏览器直连'
    direct.disabled=opening||busy
    el('previewMode').disabled=opening
    el('taskConnect').hidden=!!browser||opening||phase!=='offline'||waiting
    el('taskMap').hidden=!task.id
    if(task.id)el('taskMap').href='./?replay=latest#map/'+task.id
    text('taskPhase',busy?'正在确认':waiting?'真机已连接 · Orin 未响应':labels[phase]||'未连接')
    text('taskNote',error||task.error||task.warning||(
      phase==='synced'?'地图校验通过，已保存到数据中心。':
      phase==='syncing'?'正在无线同步点云，校验通过后自动入库。':
      phase==='processing'?'Orin 正在处理点云与 IMU，原始数据保留在机载端。':
      '最长采集 '+(limit||120)+' 秒，停止后自动建图并同步点云。'))
    text('taskTime',seconds==null?'—':Math.floor(seconds)+' / '+limit+' s')
    text('taskSize',size(task.size))
    text('taskFrames',frames??'—')
    text('taskFree',task.points?.toLocaleString()??'—')
    text('taskInfo',[task.job?'任务 '+task.job:'',seconds>0?'平均点云 '+(frames/seconds).toFixed(1)+' Hz · IMU '+(imu/seconds).toFixed(1)+' Hz':'',
      received!=null?'已传输 '+size(received):''].filter(Boolean).join(' · '))
    el('taskProgress').hidden=phase!=='syncing'
    el('taskProgress').value=task.size&&received?received/task.size:0
    el('taskStart').hidden=active
    el('taskStart').disabled=busy||!canStart||live
    el('taskStop').hidden=phase!=='recording'
    el('taskSync').hidden=phase!=='retry'
    el('taskStop').disabled=el('taskSync').disabled=busy
  }
  direct.onclick=async()=>{
    if(opening||busy)return
    if(window.as2RTC.connected)return window.as2RTC.close()
    opening=true
    error='正在建立浏览器无线会话…'
    render()
    try{
      await window.as2RTC.connect({})
      error=''
      await send('status')
    }catch(e){error=e.message}
    finally{opening=false;render()}
  }
  async function send(action){
    if(busy)return
    busy=true
    if(action!=='status'){error='';render()}
    try{
      const response=await fetch('./slam',{method:'POST',headers:{'Content-Type':'application/json'},
        signal:AbortSignal.timeout(5000),body:JSON.stringify({action})})
      const data=await response.json()
      if(!response.ok)throw Error(data.error)
      if(task.phase!==data.phase)error=''
      task=data
    }catch(e){
      if(action==='status')task={phase:'offline',error:e.message}
      else error=e.message
    }
    finally{busy=false;render()}
  }
  el('taskMode').onclick=()=>{mode=true;render()}
  el('previewMode').onclick=()=>{mode=false;render();window.dispatchEvent(new Event('resize'))}
  for(const action of ['Start','Stop','Sync'])el('task'+action).onclick=()=>send(action.toLowerCase())
  return state=>{
    if(busy||opening)return
    el('captureMode').hidden=false
    live=!!state.source
    if(mode===undefined||live)mode=!live
    if(mode&&Date.now()>=next){
      next=Date.now()+1200
      return send('status')
    }
    render()
  }
}
