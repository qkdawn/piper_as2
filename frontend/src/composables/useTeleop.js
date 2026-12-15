import {computed, reactive, shallowRef, watchEffect} from 'vue'
import {motionKeys, motionAxes, speedProfiles} from '../services/motion.js'

export function useTeleop({ui,speeds=speedProfiles,available,act,drive,stop,suspend=()=>stop(true),signal}){
  const keys=reactive(new Set())
  const axes=shallowRef(null)
  const active=computed(()=>!!keys.size||!!axes.value)
  let queued=false,down=false,generation=0
  const held=k=>Number(keys.has(k))
  function clear(){
    generation++
    queued=false
    axes.value=null
    keys.clear()
    down=false
  }
  function flush(){
    if(queued)return
    queued=true
    const ticket=generation
    act(async()=>{
      // A released control or an old gesture must never run after reacquisition.
      if(ticket!==generation)return
      queued=false
      if(!available())return clear()
      const [x,y,turn]=axes.value||motionAxes.map(([positive,negative])=>held(positive)-held(negative))
      const [forward,lateral,yaw]=speeds[ui.speed]
      const scale=Math.max(1,Math.hypot(x,y))
      const sent=await drive({vx:x*forward/scale,vy:y*lateral/scale,wz:turn*yaw,gait:ui.gait,down})
      if(!sent&&ticket===generation)clear()
    })
  }
  function press(key){
    if(!motionKeys.includes(key)||!available()||keys.has(key)||axes.value)return
    down=false
    keys.add(key)
    if(motionAxes.some(axis=>axis.every(k=>keys.has(k)))){
      clear()
      return stop(false)
    }
    flush()
  }
  function release(key){
    if(keys.delete(key))flush()
  }
  function steer(values){
    if(!available()||keys.size)return false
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
    if(!available()||active.value)return
    down=value;flush()
  }
  function pointer(event){
    if(event.button!==0||!available())return
    event.currentTarget.setPointerCapture(event.pointerId)
    press(event.currentTarget.dataset.key)
  }
  function key(e){
    return e.code?.startsWith('Key')&&motionKeys.includes(e.code.slice(3))?e.code.slice(3):null
  }
  function blur(){
    clear()
    suspend()
  }
  window.addEventListener('keydown',e=>{
    if(e.isComposing||document.querySelector('dialog[open]'))return
    if(e.code==='Escape'||e.code==='Space'){
      e.preventDefault()
      if(e.code==='Space')e.stopPropagation()
      if(!e.repeat){
        clear()
        stop(e.code==='Escape')
      }
      return
    }
    if(e.ctrlKey||e.altKey||e.metaKey||!key(e)||!available()||
      e.target.closest?.('input,textarea,select,[contenteditable]'))return
    e.preventDefault()
    if(!e.repeat)press(key(e))
  },{signal,capture:true})
  window.addEventListener('keyup',e=>release(key(e)),{signal})
  window.addEventListener('blur',blur,{signal})
  document.addEventListener('visibilitychange',()=>{if(document.hidden)blur()},{signal})
  signal?.addEventListener('abort',clear,{once:true})
  watchEffect(cleanup=>{
    if(!active.value)return
    const timer=setInterval(flush,130)
    cleanup(()=>clearInterval(timer))
  })
  return {keys, active, pointer, press, release, clear, posture, steer}
}
