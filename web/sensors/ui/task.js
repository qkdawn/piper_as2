export function taskView(el){
  const labels={offline:'未连接',idle:'就绪',starting:'正在启动',recording:'采集中',closing:'正在封包',
    ready:'等待同步',syncing:'同步中',retry:'同步暂停',synced:'已同步',failed:'采集异常'}
  let mode,task={},busy=false,error='',live=false
  const text=(id,value)=>el(id).textContent=value
  const size=n=>n==null?'—':(n/1048576).toFixed(1)+' MiB'
  function render(){
    const {phase,name,seconds,limit,frames,imu,free,received}=task
    const active=['starting','recording','closing'].includes(phase)
    const canStart=['idle','synced','failed'].includes(phase)
    el('taskDesk').hidden=!mode
    el('recordingPanel').hidden=el('previewHead').hidden=mode
    el('taskMode').disabled=live
    el('taskMode').title=live?'请先断开实时预览':''
    el('taskMode').setAttribute('aria-pressed',String(mode))
    el('previewMode').setAttribute('aria-pressed',String(!mode))
    text('taskPhase',busy?'正在确认':labels[phase]||'未连接')
    text('taskNote',error||task.error||task.warning||(active?'机器狗独立录制，断网后仍会按时停止。':
      phase==='syncing'?'传输中，完成校验后自动入库。':'结束后自动同步到电脑，机载原件保留。'))
    text('taskTime',seconds==null?'—':Math.floor(seconds)+' / '+limit+' s')
    text('taskSize',size(task.size))
    text('taskFrames',frames??'—')
    text('taskFree',free==null?'—':(free/2**30).toFixed(1)+' GiB')
    text('taskInfo',[name,seconds>0?'平均点云 '+(frames/seconds).toFixed(1)+' Hz · IMU '+(imu/seconds).toFixed(1)+' Hz':'',
      received!=null?'已传输 '+size(received):''].filter(Boolean).join(' · '))
    el('taskProgress').hidden=phase!=='syncing'
    el('taskProgress').value=task.size&&received?received/task.size:0
    el('taskSetup').disabled=busy||!canStart
    el('taskStart').hidden=active
    el('taskStart').disabled=busy||!canStart||live
    el('taskStop').hidden=phase!=='recording'
    el('taskSync').hidden=!['synced','ready','retry'].includes(phase)
    el('taskStop').disabled=el('taskSync').disabled=busy
  }
  async function send(action){
    if(busy||(action==='start'&&!el('taskSeconds').reportValidity()))return
    busy=true;error='';render()
    try{
      const response=await fetch('/task',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({action,name:task.name,seconds:el('taskSeconds').valueAsNumber,body:el('taskBody').checked})})
      const data=await response.json()
      if(!response.ok)throw Error(data.error)
      task=data
    }catch(e){error=e.message}
    finally{busy=false;render()}
  }
  el('taskType').onchange=()=>text('taskLimit',el('taskType').value==='manual'?'最长时长（秒）':'采集时长（秒）')
  el('taskMode').onclick=()=>{mode=true;render()}
  el('previewMode').onclick=()=>{mode=false;render();window.dispatchEvent(new Event('resize'))}
  for(const action of ['Start','Stop','Sync'])el('task'+action).onclick=()=>send(action.toLowerCase())
  return state=>{
    if(!state.task||busy)return
    el('captureMode').hidden=false
    live=!!state.source
    if(mode===undefined||live)mode=!live
    if(task.phase!==state.task.phase)error=''
    task=state.task
    render()
  }
}
