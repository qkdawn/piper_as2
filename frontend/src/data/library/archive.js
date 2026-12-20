export const origins={all:'全部',real:'真机',sim:'仿真',unknown:'未标明'}
export const originOf=item=>['real','sim'].includes(item.origin)?item.origin:'unknown'
export const sourceLabel=item=>origins[originOf(item)]
export const isRun=item=>!item.deleted&&(['sim','bag'].includes(item.type)||item.type==='result'&&item.timed)
export const metrics={pose:'平面轨迹 · X / Y（m）',speed:'平面速度 · m/s',wz:'Z 轴角速度 · rad/s',
  ax:'X 轴加速度 · m/s²',ay:'Y 轴加速度 · m/s²',az:'Z 轴加速度 · m/s²',height:'高度 · m',
  sigma:'定位标准差 · m',steps:'碰撞接触步数',contacts:'接触计数',size:'消息大小 · B'}

// Keep recorded sample times. Older position-only logs can still be inspected individually.
export function taskTrace(data){
  const {track,telemetry,binding}=data
  if(!telemetry||track?.length!==telemetry.length||track.length<2||!telemetry.every(([t],i)=>
    Number.isFinite(t)&&t>=0&&(i===0||t>=telemetry[i-1][0]))||telemetry.at(-1)[0]<=telemetry[0][0])
    throw Error('缺少可用于对比的时间样本')
  const samples=telemetry.map(([t,speed,sigma,steps],i)=>({ms:(t-telemetry[0][0])*1000,pose:track[i],speed,sigma,steps}))
  return {samples,topic:'任务轨迹',frameId:binding.frame,mapId:binding.version,total:samples.length,duration:samples.at(-1).ms}
}

export async function readTrace(id,signal,task=false){
  if(task){
    const response=await fetch('./patrols?id='+encodeURIComponent(id),{signal,cache:'no-store'})
    if(!response.ok)throw Error('无法读取任务结果')
    return taskTrace(await response.json())
  }
  const response=await fetch('./resources?compare='+encodeURIComponent(id),
    {signal:AbortSignal.any([signal,AbortSignal.timeout(20000)]),cache:'no-store'})
  const data=await response.json()
  if(!response.ok||!data.samples?.length)throw Error(data.error||'没有可读取的样本')
  return data
}

export function channel(run,chosen,color){
  if(!run)return
  const options=Object.keys(metrics).filter(key=>run.samples.some(s=>s[key]!=null))
  const metric=chosen||(options.includes('height')?'height':options[0])
  return {run,metric,options,color}
}

export function pairFor(items,selection){
  const runs=items.filter(isRun),chosen=selection.filter(isRun)
  const left=chosen[0]||runs.find(x=>originOf(x)==='real')||runs[0]
  const rest=runs.filter(x=>x.id!==left?.id)
  const right=chosen[1]||rest.find(x=>originOf(x)===(originOf(left)==='sim'?'real':'sim'))||
    rest.find(x=>x.type!==left.type)||rest[0]
  return [left?.id,right?.id]
}

export function alignmentIssue(a,b){
  if(!a||!b)return ''
  if(![a,b].every(run=>run.samples.filter(s=>s.pose).length>=2))return '位姿样本不足'
  if(!a.frameId||!b.frameId)return '缺少坐标系标识'
  if(a.frameId!==b.frameId)return '坐标系不同'
  if(!/^[0-9a-f]{64}$/.test(a.mapId)||!/^[0-9a-f]{64}$/.test(b.mapId))return '缺少地图指纹'
  return a.mapId===b.mapId?'':'地图指纹不同'
}

// Keep the actual sample time visible. No interpolation across missing measurements.
export function sampleAt(run,ms){
  if(!run||ms>run.duration)return
  const rows=run.samples
  let start=0,end=rows.length
  while(start<end){
    const mid=(start+end)>>>1
    if(rows[mid].ms<=ms)start=mid+1
    else end=mid
  }
  return rows[start-1]
}

export function stepTime(times,ms,direction){
  return direction<0?times.findLast(t=>t<ms):times.find(t=>t>ms)
}
