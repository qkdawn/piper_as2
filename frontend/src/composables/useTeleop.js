import {reactive, watchEffect} from 'vue'

export function useTeleop({ui,available,act,drive,takeover,stop,signal}){
  const keys=reactive(new Set())
  let queued=false,down=false
  const held=k=>Number(keys.has(k))
  function flush(){
    if(queued)return
    queued=true
    act(async()=>{
      // Read input when the navigation queue is ready, never replay a stale press.
      queued=false
      if(!available())return
      const x=held('W')-held('S'),y=held('A')-held('D')
      const rate=ui.pace/10
      const scale=rate/Math.max(1,Math.hypot(x,y))
      if(!await drive({vx:x*scale,vy:y*scale,wz:(held('Q')-held('E'))*rate*2,
        gait:ui.gait,down})){
        keys.clear()
      }
    })
  }
  function press(key){
    if(!available()||keys.has(key))return
    takeover()
    down=false
    keys.add(key);flush()
  }
  function release(key){
    if(keys.delete(key))flush()
  }
  function clear(){
    if(!keys.size)return
    keys.clear();flush()
  }
  function posture(value){
    keys.clear();down=value;flush()
  }
  function pointer(event){
    if(event.button!==0)return
    event.currentTarget.setPointerCapture(event.pointerId)
    press(event.currentTarget.dataset.key)
  }
  function key(e){
    return ({KeyZ:'Q',KeyC:'E'})[e.code]||(/^Key[WASDQE]$/.test(e.code)?e.code.slice(-1):null)
  }
  window.addEventListener('keydown',e=>{
    if(e.ctrlKey||e.altKey||e.metaKey||document.querySelector('dialog[open]')||e.target.matches('input[type=number],textarea,[contenteditable]'))return
    if(e.code==='Escape'){clear();stop();return}
    if(!key(e))return
    e.preventDefault()
    if(!e.repeat)press(key(e))
  },{signal})
  window.addEventListener('keyup',e=>release(key(e)),{signal})
  window.addEventListener('blur',clear,{signal})
  document.addEventListener('visibilitychange',()=>{if(document.hidden)clear()},{signal})
  watchEffect(cleanup=>{
    if(!keys.size)return
    const timer=setInterval(flush,130)
    cleanup(()=>clearInterval(timer))
  })
  return {keys, pointer, release, clear, posture}
}
