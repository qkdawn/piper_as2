import test from 'node:test'
import * as Vue from '../frontend/node_modules/vue/index.mjs'
import assert from 'node:assert/strict'
import {useTeleop} from '../frontend/src/composables/useTeleop.js'
import {useSimulationControl} from '../frontend/src/composables/useSimulationControl.js'

function teleop(t,speeds){
  const win=new EventTarget(),doc=new EventTarget(),tasks=[],moves=[],stops=[]
  const ui={speed:'normal',gait:'walk'}
  const allowed=Vue.ref(true)
  const scope=Vue.effectScope()
  globalThis.window=win
  globalThis.document=doc
  doc.querySelector=()=>null
  t.after(()=>{scope.stop();delete globalThis.window;delete globalThis.document})
  const tick=t.mock.method(globalThis,'setInterval',()=>{})
  const controls=scope.run(()=>useTeleop({ui,speeds,available:()=>allowed.value,act:task=>tasks.push(task),
    stop:lock=>stops.push(lock),
    drive:async value=>{moves.push(value);return true}}))
  const key=(code,props={})=>win.dispatchEvent(Object.assign(new Event('keydown',{cancelable:true}),{code,...props}))
  const up=code=>win.dispatchEvent(Object.assign(new Event('keyup'),{code}))
  const pointer=(code,pointerId=1)=>{
    const button=controls.keyButton(code)
    const event={currentTarget:{focus(){},setPointerCapture(){}},button:0,pointerId}
    controls.pointerDown(button,event)
    return cancel=>cancel?controls.pointerCancel(button,event):controls.pointerUp(button,event)
  }
  return {ui,allowed,controls,tick,tasks,moves,stops,key,up,pointer}
}

test('manual takeover coalesces input while navigation is busy',async t=>{
  t.mock.timers.enable({apis:['setTimeout']})
  const {pointer,tick,tasks,moves}=teleop(t)
  const release=pointer('KeyW')
  t.mock.timers.tick(90)
  await Vue.nextTick()
  tick.mock.calls[0].arguments[0]()
  assert.equal(tasks.length,1)
  await tasks.shift()()
  assert.equal(moves[0].vx,.30)
  release()
  pointer('KeyW')()
  t.mock.timers.tick(100)
  assert.equal(tasks.length,1)
  await tasks.shift()()
  assert.deepEqual(moves.map(m=>m.vx),[.30,0])
})

test('mixed pointer and keyboard holds keep each source until release, stop retires pending taps',async t=>{
  t.mock.timers.enable({apis:['setTimeout']})
  const {pointer,controls,key,up,ui,tasks,moves,stops}=teleop(t)
  const forward=controls.keyButton('KeyW')
  const release=pointer('KeyW')
  controls.pick('speed','brisk')
  assert.equal(ui.speed,'normal')
  t.mock.timers.tick(90)
  assert.equal(forward.pressed,true)
  key('KeyW')
  release()
  assert.equal(forward.pressed,true)
  await tasks.shift()()
  up('KeyW')
  assert.equal(forward.pressed,false)
  await tasks.shift()()
  controls.pick('speed','brisk')
  assert.equal(ui.speed,'brisk')
  const late=pointer('KeyW')
  controls.click(controls.keyButton('Space'),{})
  late()
  t.mock.timers.tick(200)
  assert.deepEqual(moves.map(m=>m.vx),[.30,0])
  assert.equal(tasks.length,0)
  assert.deepEqual(stops,[false])
})

test('retargeted field edits and cancelled pointers cannot launch delayed motion',async t=>{
  t.mock.timers.enable({apis:['setTimeout']})
  const {pointer,key,tasks,stops}=teleop(t)
  const field={composedPath:()=>[{closest:()=>true}]}
  key('KeyW',field)
  key('Space',field)
  key('KeyW',{shiftKey:true})
  assert.equal(tasks.length,0)
  assert.deepEqual(stops,[])
  pointer('KeyW')(true)
  t.mock.timers.tick(200)
  assert.equal(tasks.length,0)
  assert.deepEqual(stops,[false])
})

test('WASD and Z/C use the configured speed profile, never Q/E or an unarmed command',async t=>{
  const {controls,key,up,tasks,moves,allowed}=teleop(t,{normal:[.27,.13,.48]})
  allowed.value=false
  key('KeyZ')
  controls.posture(true)
  allowed.value=true
  for(const code of ['KeyQ','KeyE'])key(code)
  key('KeyC',{repeat:true})
  assert.equal(tasks.length,0)
  for(const code of ['W','S','A','D','Z','C']){
    key('Key'+code)
    await tasks.shift()()
    up('Key'+code)
  }
  await tasks.shift()()
  assert.deepEqual(moves.map(({vx,vy,wz})=>[vx,vy,wz]),[
    [.27,0,0],[-.27,0,0],[0,.13,0],[0,-.13,0],[0,0,.48],[0,0,-.48],[0,0,0]
  ])
})

test('opposed directions cancel all inputs including a previously queued combination', async t=>{
  const {controls,key,tasks,moves,stops}=teleop(t)
  for(const keycode of ['KeyW','KeyA','KeyS'])key(keycode)
  await tasks.shift()()
  assert.equal(controls.keys.size,0)
  assert.deepEqual(stops,[false])
  assert.deepEqual(moves,[])
})

test('Space stops and Escape, blur or a hidden document revoke queued input',async t=>{
  const {controls,key,tasks,moves,stops}=teleop(t)
  for(const command of ['Space','Escape']){
    key('KeyW')
    key(command)
    assert.equal(controls.keys.size,0)
    await tasks.shift()()
  }
  controls.posture(true)
  window.dispatchEvent(new Event('blur'))
  await tasks.shift()()
  controls.steer([0,1,0,0])
  document.hidden=true
  document.dispatchEvent(new Event('visibilitychange'))
  await tasks.shift()()
  assert.equal(controls.active.value,false)
  assert.deepEqual(stops,[false,true,true,true])
  assert.deepEqual(moves,[])
})

test('proportional sticks keep their signs and stop without retaining old input',async t=>{
  const {controls,tasks,moves,key}=teleop(t)
  controls.steer([.5,.25,-.4,0])
  key('KeyW')
  await tasks.shift()()
  assert.equal(moves[0].vx,.075)
  assert.equal(moves[0].vy,-.08)
  assert.ok(Math.abs(moves[0].wz-.22)<1e-8)
  controls.steer([])
  await tasks.shift()()
  assert.deepEqual(moves[1],{vx:0,vy:0,wz:0,down:false,gait:'walk'})
})

function patrol(){
  const live=Vue.shallowRef({phase:'running',run:'sim',frame:12,revision:4,speed:.2,yaw_rate:0,goal:[2,0,0],completed:1})
  const online=Vue.ref(true)
  const tasks=[],ops=[],errors=[]
  const access=useSimulationControl({live,online,act:fn=>tasks.push(fn),clear:()=>{},matches:s=>s.goal[0]===2,
    fail:e=>errors.push(e),send:async op=>{ops.push(op);live.value.revision++;return true}})
  function snapshot(patch){
    live.value={...live.value,frame:live.value.frame+1,...patch}
    access.observe()
  }
  return {access,ops,errors,snapshot,online,run:()=>tasks.shift()()}
}

test('takeover awaits a stationary paused frame, then confirms replanning only the remaining patrol',async()=>{
  const {access,run,snapshot,ops}=patrol()
  access.enable()
  assert.equal(access.movable.value,false)
  await run()
  snapshot({phase:'running'})
  assert.equal(access.movable.value,false)
  snapshot({phase:'paused',speed:0,yaw_rate:undefined})
  assert.equal(access.movable.value,false)
  snapshot({speed:.05,yaw_rate:0})
  assert.equal(access.movable.value,false)
  snapshot({speed:0})
  assert.equal(access.movable.value,true)
  snapshot({phase:'manual'})
  access.returnTask()
  assert.equal(access.movable.value,false)
  await run()
  assert.equal(access.state.confirmation,null)
  snapshot({phase:'paused'})
  assert.equal(access.state.confirmation.completed,1)
  assert.deepEqual(ops,['pause','pause'])
  access.confirm()
  await run()
  assert.deepEqual(ops,['pause','pause','resume'])
})

test('a task change, disconnection or page exit cannot deliver a delayed grant or resume',async()=>{
  for(const reason of ['new revision','offline','exit','new goal']){
    const {access,run,snapshot,ops,online}=patrol()
    access.enable()
    await run()
    if(reason==='offline')online.value=false
    if(reason==='exit')access.release()
    snapshot({phase:'paused',speed:0,revision:reason==='new revision'?7:5,goal:reason==='new goal'?[3,1,0]:[2,0,0]})
    assert.equal(access.movable.value,false)
    assert.deepEqual(ops,['pause'])
  }
  const {access,run,snapshot,ops,errors}=patrol()
  access.enable()
  await run()
  snapshot({phase:'paused',speed:0})
  access.returnTask()
  await run()
  snapshot({})
  access.confirm()
  snapshot({revision:12})
  await run()
  assert.deepEqual(ops,['pause','pause'])
  assert.deepEqual(errors,['任务已变化，请重新确认剩余目标'])
})

test('leaving the simulation requests a stop for active motion even before the watch token arrives',()=>{
  for(const phase of ['running','starting','manual','mapping','ready','paused']){
    const {access,snapshot}=patrol()
    snapshot({phase})
    assert.equal(access.release(),['running','starting','manual'].includes(phase),phase)
    assert.equal(access.movable.value,false)
  }
})
