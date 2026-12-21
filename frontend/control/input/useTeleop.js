import {computed, reactive, shallowRef, watchEffect} from 'vue'
import {createMotionSettings, keyCap, motionButtons, motionAxes} from './motion.js'
import {modeCommands} from '../drive/useDeviceModes.js'
import {typing, useMotionInput} from './useMotionInput.js'

export function useTeleop({ui,config,available,act,drive,stop,device,suspend=()=>stop(true),signal}){
  const settings=createMotionSettings(config)
  const keys=reactive(new Set())
  const sources=new Map()
  const axes=shallowRef(null)
  const active=computed(()=>!!keys.size||!!axes.value)
  const ready=()=>!signal?.aborted&&!document.hidden&&!device?.pending.value&&available()
  const input=useMotionInput({
    press,release,active:()=>active.value,canStart:()=>ready()&&!axes.value,
    execute:()=>brake(false),cancel:()=>brake(false),
  })
  const speedLocked=computed(()=>active.value||!!input.pointers.size)
  const buttons=new Map(Object.entries(motionButtons).map(([code,button])=>[code,{
    ...button,code,
    get pressed(){return keys.has(button.key)},
    get disabled(){return !!button.key&&(!ready()||!!axes.value)},
  }]))
  if(device)for(const option of modeCommands.values()){
    buttons.set(option.code,{
      ...option,
      get disabled(){return speedLocked.value||!ready()||device.disabled.value},
    })
  }
  function executeCommand(button){
    if(!device||!button||button.disabled)return
    act(()=>{if(!button.disabled)return device.request(button)})
  }
  const setSpeeds=next=>!speedLocked.value&&settings.setSpeeds(next)
  let queued=false,down=false,generation=0,tap
  const held=k=>Number(keys.has(k))
  function clear(){
    generation++
    queued=false
    clearTimeout(tap)
    input.clearPointers()
    sources.clear()
    axes.value=null
    keys.clear()
    down=false
  }
  function brake(lock){
    clear()
    stop(lock)
  }
  function flush(){
    if(queued)return
    queued=true
    const ticket=generation
    act(async()=>{
      // A released control or an old gesture must never run after reacquisition.
      if(ticket!==generation)return
      queued=false
      if(!ready())return clear()
      const [x,y,turn]=axes.value||motionAxes.map(([positive,negative])=>held(positive)-held(negative))
      const [forward,lateral,yaw]=settings.speeds.value
      const scale=Math.max(1,Math.hypot(x,y))
      const sent=await drive({vx:x*forward/scale,vy:y*lateral/scale,wz:turn*yaw,down})
      if(!sent&&ticket===generation)clear()
    })
  }
  function press({key},source){
    if(!key||!ready()||axes.value||sources.has(source))return
    if(source===null){
      if(active.value)return
      // A tap is shorter than one renewal interval. Cancelling discards it
      // even if the transport queue has not yet delivered the first command.
      tap=setTimeout(()=>release(null),100)
    }
    sources.set(source,key)
    if(keys.has(key))return
    down=false
    keys.add(key)
    if(motionAxes.some(axis=>axis.every(k=>keys.has(k))))return brake(false)
    flush()
  }
  function release(source){
    const key=sources.get(source)
    if(!sources.delete(source)||[...sources.values()].includes(key))return
    keys.delete(key)
    flush()
  }
  function steer(values){
    if(!ready()||keys.size||input.pointers.size)return false
    // useSticks gives positive forward and right. Nav2 uses left-positive y/yaw.
    const [right,forward,turn]=values
    const wasActive=!!axes.value
    axes.value=right||forward||turn?[forward,-right,-turn]:null
    if(wasActive!==!!axes.value){
      down=false
      flush()
    }
    return true
  }
  function posture(value){
    if(!ready()||speedLocked.value)return
    down=value;flush()
  }
  function blur(){
    clear()
    suspend()
  }
  window.addEventListener('keydown',e=>{
    if(e.isComposing||document.querySelector('dialog[open]'))return
    // A customizable native select sends Escape through the page before it closes.
    if(e.code==='Escape'&&globalThis.CSS?.supports('selector(select:open)')&&document.querySelector('select:open')){
      if(active.value)brake(true)
      e.stopPropagation()
      return
    }
    if(e.code==='Escape'||e.code==='Space'){
      if(e.code==='Space'&&!active.value&&typing(e))return
      e.preventDefault()
      if(e.code==='Space')e.stopPropagation()
      if(!e.repeat)brake(e.code==='Escape')
      return
    }
    const button=buttons.get(e.code)
    if(!button||button.disabled)return
    if(button.key)return input.keyDown(button,e)
    if(!e.repeat&&!e.shiftKey&&!typing(e)){
      e.preventDefault()
      executeCommand(button)
    }
  },{signal,capture:true})
  window.addEventListener('keyup',input.keyUp,{signal})
  window.addEventListener('workspace:settings-open',()=>{if(active.value||input.pointers.size||queued||down)blur()},{signal})
  window.addEventListener('blur',blur,{signal})
  document.addEventListener('visibilitychange',()=>{if(document.hidden)blur()},{signal})
  signal?.addEventListener('abort',clear,{once:true})
  watchEffect(cleanup=>{
    if(!active.value)return
    const timer=setInterval(flush,130)
    cleanup(()=>clearInterval(timer))
  })
  return {keys,active,clear,posture,steer,device,executeCommand,control:ui,keyButton:code=>buttons.get(code),
    label:keyCap,...input,...settings,speedLocked,setSpeeds,resetSpeeds:()=>setSpeeds(settings.defaults)}
}
