const validXY=p=>Array.isArray(p)&&Number.isFinite(p[0])&&Number.isFinite(p[1])
const measured=x=>Number.isFinite(x)&&x>=0
const change=(value,origin)=>measured(origin)&&measured(value)&&value>=origin?value-origin:undefined

// Keep the initial plan distinct from the sampled trajectory, even after replanning.
export function plannedPath(path){
  if(!path?.length||!path.every(validXY))return
  const count=Math.min(path.length,4096)
  return Array.from({length:count},(_,i)=>path[count===1?0:Math.round(i*(path.length-1)/(count-1))].slice(0,2))
}

export function linkRecording(task,id){
  if(!task.source&&task.environment==='sim'&&/^sim-[a-f0-9]{32}$/.test(id))task.source=id
}

export function recordMetrics(task,frame,origin){
  const speed=measured(frame.speed)?frame.speed:null
  const sigma=measured(frame.uncertainty)?frame.uncertainty:null
  if(speed!==null)task.speedMax=Math.max(task.speedMax??0,speed)
  if(sigma!==null)task.uncertaintyMax=Math.max(task.uncertaintyMax??0,sigma)
  const contacts=change(frame.contacts,origin.contacts)
  if(Number.isSafeInteger(contacts))task.contacts=contacts
  const travel=change(frame.travel,origin.travel)
  if(travel!=null)task.travel=travel
  return {speed,sigma,contacts:Number.isSafeInteger(contacts)?contacts:null}
}

// Track and telemetry share indices, even when an extended run is downsampled.
function appendSample(task,xy,row){
  if(task.track.length>=4096){
    task.track=task.track.filter((_,i)=>i%2===0)
    task.telemetry=task.telemetry.filter((_,i)=>i%2===0)
  }
  task.track.push(xy.slice(0,2))
  task.telemetry.push(row)
}

// Grid playback measures simulated time and distance between sampled positions.
// Keep the finished track visible, but hand the result to storage only once.
export function gridRun({binding,route,environment,total,path}){
  const label=environment==='sim'?'栅格预演':'路径预览'
  const task={binding,environment,total,started:Date.now(),plan:plannedPath(path.map(p=>p.xy)),
    track:[],telemetry:[],travel:0}
  let at=0,active=true
  return {
    get active(){return active},
    get track(){return task.track},
    observe(xy,elapsed,phase,recordingId){
      if(!active)return
      linkRecording(task,recordingId)
      const last=task.track.at(-1)
      const delta=last?Math.hypot(xy[0]-last[0],xy[1]-last[1]):0
      if(!last||delta>0){
        const speed=last&&phase!=='manual'&&elapsed>at?delta/(elapsed-at):null
        if(speed!==null)task.speedMax=Math.max(task.speedMax??0,speed)
        task.travel+=delta
        appendSample(task,xy,[elapsed,speed,null,null])
      }
      at=elapsed
    },
    finish(status,completed,duration){
      if(!active)return
      active=false
      if(!binding)return
      const name=(route?.name||binding.name).slice(0,36)+' · '+label
      return {...task,name,routeId:route?.id,status,completed,duration,message:label+'，仅在本机栅格上运行。'}
    }
  }
}

// One entry covers the original task, including braking, a manual detour and
// any explicit resumes. Read the localized map pose, never the simulator truth.
export function missionHistory(save, report) {
  let task=null, origin
  let received
  const sample=(frame,recordingId)=>{
    if(frame.evaluation && Array.isArray(frame.commands) && Number.isSafeInteger(frame.commandCount)){
      task.evaluation=frame.evaluation
      task.commands??=[]
      const pending=frame.commandCount-received
      if(pending>0){
        const batch=frame.commands.slice(-pending).slice(0,4096-task.commands.length)
        if(batch.length<pending)task.truncated=true
        task.commands.push(...batch)
        received=frame.commandCount
      }
    }
    linkRecording(task,recordingId)
    const {speed,sigma,contacts}=recordMetrics(task,frame,origin)
    const p=frame.pose
    if(!validXY(p))return
    const last=task.track.at(-1)
    if(last&&Math.hypot(last[0]-p[0],last[1]-p[1])<.01)return
    appendSample(task,p,[change(frame.t,origin.t)??null,speed,sigma,contacts])
  }
  function finish(status,message=''){
    if(!task)return
    const {run,...entry}=task
    task=null
    const duration=(Date.now()-entry.started)/1000
    // Keep long runs within the patrol endpoint's 1 MiB request limit.
    if(entry.commands){
      const room=1000000-JSON.stringify({...entry,commands:[]}).length
      let used=0
      const limit=entry.commands.findIndex(row=>(used+=JSON.stringify(row).length+1)>room)
      if(limit>=0){
        entry.commands.length=limit
        entry.truncated=true
      }
    }
    save({...entry,status,duration:Math.max(0,duration),message:message.slice(0,160)})
      .then(saved=>report({id:saved.id,status,nearby:entry.nearby,completed:entry.completed,total:entry.total,travel:entry.travel}))
      .catch(e=>report({error:'未能保存任务结果 · '+e.message}))
  }
  return {
    begin(frame,binding,route,total,recordingId){
      if(!binding||!frame.run||task?.run===frame.run)return
      if(task)finish('interrupted','仿真实例已切换')
      if(frame.mapId!==binding.version||frame.mapFrame!==binding.frame)return
      const name=route?.name||(frame.waypoints?.length?'多点巡检':'单点导航')
      task={run:frame.run,binding,routeId:route?.id,name,environment:'sim',
        started:Date.now(),total,completed:frame.completed||0,track:[],telemetry:[],plan:plannedPath(frame.path)}
      received=0
      origin={t:frame.t,contacts:frame.contacts,travel:frame.travel}
      sample(frame,recordingId)
    },
    observe(frame,recordingId){
      if(!task)return
      if(frame.run!==task.run||!frame.active)return finish('interrupted','仿真实例已结束')
      if(frame.phase==='error')return finish('failed',frame.note||'运行异常')
      if(frame.mapId!==task.binding.version||frame.mapFrame!==task.binding.frame){
        return finish('interrupted','地图版本或坐标系改变')
      }
      // ROS publishes the cumulative list for the current task, including prior loops.
      if(frame.nearby?.length)task.nearby=frame.nearby.map(stop=>({...stop,goal:[...stop.goal],actual:[...stop.actual]}))
      if(frame.phase!=='localizing')sample(frame,recordingId)
      task.completed=Math.min(task.total,Math.max(task.completed,frame.completed||0))
      if(frame.phase==='arrived'){
        task.completed=task.total
        finish(task.nearby?.length?'completed':'arrived')
      }else if(frame.phase==='blocked')finish('blocked',frame.note||'目标未通过')
      else if(frame.phase==='ready'&&!frame.goal)finish('cancelled')
    },
    finish,
  }
}
