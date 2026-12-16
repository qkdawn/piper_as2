import {settled} from '../composables/useSimulationControl.js'

const idle=s=>['ready','arrived','unmapped'].includes(s.phase)
const still=s=>settled(s)&&!s.cmd?.some(v=>v!==0)

// Selecting a resource does not grant permission to launch a new instance.
// Changing maps should keep the plant running whenever it can be reused.
export function switchPlan(target,s,{manual,recording,replaying,pending}){
  const scene=!!target.scene
  const survey=s.phase==='mapping'
  const task=s.active&&!idle(s)&&!['manual','mapping','boot','localizing'].includes(s.phase)
  const shutdown=s.active&&(scene||survey)
  const cancel=task||s.phase==='manual'&&s.goal
  const brake=s.active&&(!still(s)||s.phase==='manual')
  const op=shutdown?'shutdown':cancel?'cancel':brake?'pause':null
  const changes=[]
  if(survey)changes.push('放弃本次未完成的建图')
  else if(cancel||pending)changes.push('结束当前'+(s.waypoints?.length?'巡检':'导航任务'))
  if(manual)changes.push('锁定遥控')
  if(recording)changes.push('结束录制')
  if(replaying)changes.push('退出回放')
  if(shutdown)changes.push('结束当前仿真')
  else if(brake&&!cancel&&!manual)changes.push('停止移动')
  if(!changes.length)return {op}
  const note=shutdown?'切换后仿真不会自动启动。':
    target.mapId&&s.active?'机器人停稳后将原位重新定位。':''
  return {op,prompt:{
    name:target.name,kind:scene?'场景':'地图',
    effects:'将'+changes.join('、')+'。'+note,
    action:shutdown||cancel||recording?'结束并切换':'确认切换',
  }}
}

// Do not treat an HTTP acknowledgement as a stopped robot. Require a
// subsequent frame from the same run, or the completed shutdown.
export function switchReady(ticket,s){
  if(ticket.run!==s.run||ticket.revision!==s.revision||s.phase==='error')
    throw Error('仿真状态已变化，请重新选择')
  if(ticket.op==='shutdown')return !s.active&&s.phase==='offline'
  if(!s.active||s.mapId!==ticket.mapId)throw Error('地图已变化，请重新选择')
  return s.frame>ticket.frame&&idle(s)&&still(s)&&(!s.goal||s.phase==='arrived')
}
