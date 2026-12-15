// One entry covers the original task, including braking, a manual detour and
// any explicit resumes. Read the localized map pose, never the simulator truth.
export function missionHistory(save, report) {
  let task=null
  const sample=frame=>{
    const p=frame.pose
    if(!p||!Number.isFinite(p[0])||!Number.isFinite(p[1]))return
    const {track}=task, last=track.at(-1)
    if(last&&Math.hypot(last[0]-p[0],last[1]-p[1])<.01)return
    if(track.length>=4096)task.track=track.filter((_,i)=>i%2===0)
    task.track.push(p.slice(0,2))
  }
  function finish(status,message=''){
    if(!task)return
    const {run,...entry}=task
    task=null
    const duration=(Date.now()-entry.started)/1000
    save({...entry,status,duration:Math.max(0,duration),message:message.slice(0,160)})
      .then(saved=>report({id:saved.id,status,completed:entry.completed,total:entry.total}))
      .catch(e=>report({error:'未能保存任务结果 · '+e.message}))
  }
  return {
    begin(frame,binding,route,total){
      if(!binding||!frame.run||task?.run===frame.run)return
      if(task)finish('interrupted','仿真实例已切换')
      const name=route?.name||(frame.waypoints?.length?'多点巡检':'单点导航')
      task={run:frame.run,binding,routeId:route?.id,name,environment:'sim',
        started:Date.now(),total,completed:frame.completed||0,track:[]}
      sample(frame)
    },
    observe(frame){
      if(!task)return
      if(frame.run!==task.run||!frame.active)return finish('interrupted','仿真实例已结束')
      if(frame.phase==='error')return finish('failed',frame.note||'运行异常')
      if(frame.mapId!==task.binding.version||frame.mapFrame!==task.binding.frame){
        return finish('interrupted','地图版本或坐标系改变')
      }
      if(frame.phase!=='localizing')sample(frame)
      task.completed=Math.min(task.total,Math.max(task.completed,frame.completed||0))
      if(frame.phase==='arrived'){
        task.completed=task.total
        finish('arrived')
      }else if(frame.phase==='blocked')finish('blocked',frame.note||'目标未通过')
      else if(frame.phase==='ready'&&!frame.goal)finish('cancelled')
    },
    finish,
  }
}
