import {computed, shallowReactive} from 'vue'

export const settled=frame=>[frame.speed,frame.yaw_rate].every(v=>Number.isFinite(v)&&Math.abs(v)<.02)
const autonomous=phase=>['planning','starting','running'].includes(phase)
export const manualSurvey=s=>s.phase==='mapping'&&s.manualMapping===true
const controllable=s=>manualSurvey(s)||['ready','arrived','paused','manual'].includes(s.phase)

// The command response advances the supervisor revision. Only a later simulation
// frame can confirm that the controller has stopped and the robot is stationary.
export function useSimulationControl({live,online,act,send,clear,fail,matches,returnRun=null}){
  const state=shallowReactive({granted:false,waiting:null,confirmation:null,saving:null,returnRun})
  const movable=computed(()=>state.granted&&online.value&&controllable(live.value))
  const canEnable=computed(()=>online.value&&!state.saving&&!state.waiting&&!state.confirmation&&
    (manualSurvey(live.value)?!!live.value.map:['ready','arrived','preview','paused','blocked','running','starting'].includes(live.value.phase)))
  const canSave=computed(()=>online.value&&manualSurvey(live.value)&&!!live.value.map&&
    !state.waiting&&!state.saving)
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
    if(state.saving||!online.value||!moving&&intent==='lock')return
    const ticket=state.waiting={run:s.run,frame:s.frame,start:performance.now(),intent,
      survey:manualSurvey(s),task:!!s.goal&&s.phase!=='arrived'}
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
    if((manualSurvey(s)||['ready','arrived'].includes(s.phase))&&settled(s))state.granted=true
    else pause('takeover')
  }
  function stop(lock=true){
    pause(!lock&&state.granted?'hold':'lock')
  }
  function observe(){
    const s=live.value
    const save=state.saving
    if(save){
      // A survey with too few observations can return from saving to manual
      // input. Keep control locked until the operator explicitly enables it.
      if(save.run!==s.run||s.phase!=='mapping')state.saving=null
      else if(!manualSurvey(s))save.accepted=true
      else if(save.accepted||performance.now()-save.start>4500)state.saving=null
    }
    if(state.returnRun!==s.run||!s.goal||s.phase==='arrived')state.returnRun=null
    if(!online.value){
      if(state.granted||state.waiting||state.confirmation)release()
      return
    }
    const pending=state.waiting
    if(!pending){
      if(state.granted&&!controllable(s))release()
      if(state.confirmation&&(s.phase!=='paused'||!returning.value))state.confirmation=null
      if(s.phase==='running')state.returnRun=null
      return
    }
    if(pending.run!==s.run||pending.survey!==manualSurvey(s)||performance.now()-pending.start>4500||
       pending.revision!=null&&s.revision>pending.revision){
      release()
      fail('未确认仿真已停止，控制已锁定')
      return
    }
    if(pending.revision==null||s.revision!==pending.revision||!(s.frame>pending.frame)||
       !manualSurvey(s)&&!['paused','ready','arrived'].includes(s.phase)||!settled(s))return
    state.waiting=null
    if(pending.intent==='lock')return
    if(pending.intent==='save'){
      act(async()=>{
        if(!canSave.value||live.value.run!==pending.run||live.value.revision!==pending.revision)
          return fail('建图状态已变化，请重新确认保存')
        state.saving={run:pending.run,start:performance.now(),accepted:false}
        if(!await send('save_map'))state.saving=null
      })
      return
    }
    if(pending.task&&(s.phase!=='paused'||!s.goal||!matches(s))){
      fail('原任务已变化，控制已锁定')
      return
    }
    if(pending.intent==='return')return ask()
    if(s.phase==='paused'&&s.goal)state.returnRun=s.run
    state.granted=true
  }
  return {state,movable,canEnable,canSave,returning,enable,stop,release,observe,ask,confirm,
    save(){if(canSave.value)pause('save')},
    returnTask:()=>pause('return')}
}
