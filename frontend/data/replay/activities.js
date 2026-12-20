import {sensorRequest} from '../../app/workspace.js'
import {recordMetrics} from '../../navigation/mission/missionHistory.js'
import {settled} from '../../control/input/motion.js'

const endpoint=()=>location.pathname==='/'?'/activities':'/sensors/activities'
const writes=new Set()
export async function loadActivities(){
  // A page switch can submit a final session and open the library in the same tick.
  const url=endpoint()
  await Promise.all(writes)
  return sensorRequest(url)
}
export function activityAction(op,rows,value){
  if(op==='export'){
    const a=document.createElement('a')
    a.href=URL.createObjectURL(new Blob([JSON.stringify(rows,null,2)],{type:'application/json'}))
    a.download='运行记录.json'
    a.click()
    setTimeout(()=>URL.revokeObjectURL(a.href),1000)
    return
  }
  const ids=rows.map(r=>r.id)
  const extra={rename:{name:value},classify:value,purge:{confirm:ids}}
  return sensorRequest(endpoint(),{op,ids,...extra[op]})
}

// Submit only a closed summary. Neither the motion loop nor stop/release waits for disk I/O.
function writer(){
  const url=endpoint()
  return item=>{
    const request=store(url,item)
    writes.add(request)
    request.finally(()=>writes.delete(request))
  }
}
async function store(url,item){
  try{
    const response=await fetch(url,{
      method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({op:'record',item}),
      keepalive:true,priority:'low',signal:AbortSignal.timeout(6000),
    })
    if(!response.ok)throw Error((await response.json()).error||'写入失败')
  }catch(error){console.warn('未能保存运行摘要',error)}
}
const seconds=start=>Math.max(0,(Date.now()-start)/1000)

// An accepted command is the only evidence available here. Do not infer base motion
// or distance from a requested velocity or from the length of a control lease.
export function liveActivity(save=writer()){
  let start
  return {
    accepted(){start??=Date.now()},
    finish(interrupted=false){
      if(start==null)return
      const created=start
      start=null
      save({mode:'manual',origin:'real',created,seconds:seconds(created),
        status:interrupted?'interrupted':'completed',
        message:interrupted?'控制会话中断，请核实设备状态':''})
    },
  }
}

const digest=value=>/^[0-9a-f]{64}$/.test(value)
function startSession(mode,s,scene){
  const item={mode,origin:'sim',created:Date.now(),sceneId:scene.id,scene:scene.name}
  if(digest(s.sceneVersion))item.sceneVersion=s.sceneVersion
  if(mode==='manual'&&s.phase!=='mapping'&&s.mapFrame==='map'&&digest(s.mapId)){
    Object.assign(item,{frame:'map',version:s.mapId})
  }
  return {run:s.run,item,origin:{travel:s.travel,contacts:s.contacts}}
}

function sample(task,s,source){
  const {item,origin}=task
  recordMetrics(item,s,origin)
  if(!item.source&&/^sim-[a-f0-9]{32}$/.test(source))item.source=source
  if(item.mode==='mapping'){
    if(s.localization)item.algorithm=s.localization
    if(Number.isFinite(s.map?.res))item.resolution=s.map.res
    return
  }
  const p=s.pose
  if(!item.version||s.mapId!==item.version||s.mapFrame!=='map'||!s.localized||
    !Number.isFinite(p?.[0])||!Number.isFinite(p?.[1]))return
  item.track??=[]
  const last=item.track.at(-1)
  if(last&&Math.hypot(p[0]-last[0],p[1]-last[1])<.05)return
  if(item.track.length>=128)item.track=item.track.filter((_,i)=>i%2===0)
  item.track.push([p[0],p[1]])
}

// Follow only actions accepted for this tab. A read-only observer of the same
// instance must not write a second record for another operator's survey.
export function simulationActivity(save=writer()){
  const tasks={}
  let launching=false
  function finish(mode,status,message=''){
    if(!tasks[mode])return
    const {item}=tasks[mode]
    delete tasks[mode]
    save({...item,status,message:message.slice(0,200),seconds:seconds(item.created)})
  }
  function close(status='interrupted',message='离开仿真工作台'){
    launching=false
    finish('manual',status,message)
    finish('mapping',status,message)
  }
  return {
    accepted(op,command,s,scene,source){
      if(['rebuild','survey'].includes(op))launching=true
      if(op==='shutdown')return close('cancelled','已结束仿真')
      if(op==='drive'&&!tasks.manual&&[command.vx,command.vy,command.wz].some(v=>Math.abs(v)>0)){
        tasks.manual=startSession('manual',s,scene)
        sample(tasks.manual,s,source)
      }
      if(op==='pause'&&tasks.manual)tasks.manual.stopping=true
      if(['save_map','plan','patrol','go','resume'].includes(op))finish('manual','completed')
    },
    observe(s,scene,source){
      if(s.phase==='error')return close('failed',s.note||'仿真异常')
      if(launching&&s.active&&s.phase==='mapping'){
        launching=false
        tasks.mapping=startSession('mapping',s,scene)
      }
      for(const mode of Object.keys(tasks)){
        const task=tasks[mode],item=task.item
        if(s.run!==task.run||!s.active||s.scene!==item.sceneId)
          return close('interrupted','仿真实例已变化')
        if(mode==='mapping'&&s.phase!=='mapping'){
          if(s.phase==='stopping')continue
          if(s.mapFrame==='map'&&digest(s.mapId))Object.assign(item,{version:s.mapId,frame:'map'})
          if(s.mapAlgorithm)item.algorithm=s.mapAlgorithm
          if(item.version||s.phase==='ready')finish(mode,'completed')
          continue
        }
        if(mode==='manual'&&item.version&&item.version!==s.mapId){
          finish(mode,'interrupted','地图版本已变化')
          continue
        }
        sample(task,s,source)
        if(task.stopping&&settled(s))finish(mode,'completed')
      }
    },
    leave(s){if(s&&settled(s))finish('manual','completed');else finish('manual','interrupted','已离开遥控页面')},
    close,
  }
}
