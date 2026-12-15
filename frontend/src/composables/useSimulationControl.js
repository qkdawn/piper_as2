import {computed, shallowReactive} from 'vue'

const settled=frame=>Math.abs(frame.speed??0)<.02&&Math.abs(frame.yaw_rate??0)<.02
const autonomous=phase=>['planning','starting','running'].includes(phase)
const controllable=phase=>['ready','arrived','paused','manual'].includes(phase)

// The command response advances the supervisor revision. Only a later simulation
// frame can confirm that the controller has stopped and the robot is stationary.
export function useSimulationControl({live,online,act,send,clear,fail,matches,returnRun=null}){
  const state=shallowReactive({granted:false,waiting:null,confirmation:null,returnRun})
  const movable=computed(()=>state.granted&&online.value&&controllable(live.value.phase))
  const canEnable=computed(()=>online.value&&!state.waiting&&!state.confirmation&&
    ['ready','arrived','preview','paused','blocked','running','starting'].includes(live.value.phase))
  const returning=computed(()=>!!state.returnRun&&state.returnRun===live.value.run&&
    !!live.value.goal&&matches(live.value))

  function release(){
    const moving=state.granted||!!state.waiting||autonomous(live.value.phase)||live.value.phase==='manual'
    state.granted=false
    state.waiting=state.confirmation=null
    return clear()||moving
  }
  function ask(){
    const s=live.value
    if(!online.value||!returning.value||s.phase!=='paused'||!settled(s))return
    state.confirmation={run:s.run,revision:s.revision,completed:s.completed}
  }
  function confirm(){
    const ticket=state.confirmation
    state.confirmation=null
    if(!ticket)return
    act(async()=>{
      const s=live.value
      if(!online.value||!returning.value||s.phase!=='paused'||!settled(s)||
          ticket.revision!==s.revision||ticket.run!==s.run||ticket.completed!==s.completed){
        fail('任务已变化，请重新确认剩余目标')
        return
      }
      // Nav2 resume plans from the current pose and keeps the completed stations.
      await send('resume')
    })
  }
  function pause(intent){
    const s=live.value
    const moving=release()
    if(!online.value||!moving&&intent==='lock')return
    const ticket=state.waiting={run:s.run,frame:s.frame,start:performance.now(),intent,
      task:!!s.goal&&s.phase!=='arrived'}
    act(async()=>{
      const sent=await send('pause')
      if(state.waiting!==ticket)return
      if(!sent){state.waiting=null;return}
      ticket.revision=live.value.revision
    })
  }
  function enable(){
    if(!canEnable.value)return
    const s=live.value
    if(['ready','arrived'].includes(s.phase)&&settled(s))state.granted=true
    else pause('takeover')
  }
  function stop(lock=true){
    pause(!lock&&state.granted?'hold':'lock')
  }
  function observe(){
    const s=live.value
    if(state.returnRun!==s.run||!s.goal||s.phase==='arrived')state.returnRun=null
    if(!online.value){
      if(state.granted||state.waiting||state.confirmation)release()
      return
    }
    const pending=state.waiting
    if(!pending){
      if(state.granted&&!controllable(s.phase))release()
      if(state.confirmation&&(s.phase!=='paused'||!returning.value))state.confirmation=null
      if(s.phase==='running')state.returnRun=null
      return
    }
    if(pending.run!==s.run||performance.now()-pending.start>4500||
       pending.revision!=null&&s.revision>pending.revision){
      release()
      fail('未确认仿真已停止，控制已锁定')
      return
    }
    if(pending.revision==null||s.revision!==pending.revision||!(s.frame>pending.frame)||
       !['paused','ready','arrived'].includes(s.phase)||!settled(s))return
    state.waiting=null
    if(pending.intent==='lock')return
    if(pending.task&&(s.phase!=='paused'||!s.goal||!matches(s))){
      fail('原任务已变化，控制已锁定')
      return
    }
    if(pending.intent==='return')return ask()
    if(s.phase==='paused'&&s.goal)state.returnRun=s.run
    state.granted=true
  }
  return {state,movable,canEnable,returning,enable,stop,release,observe,ask,confirm,
    returnTask:()=>pause('return')}
}
