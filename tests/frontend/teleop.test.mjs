import test from 'node:test'
import * as Vue from 'vue'
import assert from 'node:assert/strict'
import {useTeleop} from '../../frontend/control/input/useTeleop.js'
import {simulationControlConfig,useSimulationControl,useSimulationModes} from '../../frontend/simulation/session/useSimulationControl.js'

function teleop(t,config,device){
  const win=new EventTarget(),doc=new EventTarget(),tasks=[],moves=[],stops=[]
  const ui=Vue.shallowReactive({})
  const allowed=Vue.ref(true)
  const scope=Vue.effectScope()
  globalThis.window=win
  globalThis.document=doc
  doc.querySelector=()=>null
  t.after(()=>{scope.stop();delete globalThis.window;delete globalThis.document})
  const tick=t.mock.method(globalThis,'setInterval',()=>{})
  const controls=scope.run(()=>useTeleop({ui,config,device,available:()=>allowed.value,act:task=>tasks.push(task),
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
  assert.equal(moves[0].vx,.12)
  release()
  pointer('KeyW')()
  t.mock.timers.tick(100)
  assert.equal(tasks.length,1)
  await tasks.shift()()
  assert.deepEqual(moves.map(m=>m.vx),[.12,0])
})

test('mixed pointer and keyboard holds keep each source until release, stop retires pending taps',async t=>{
  t.mock.timers.enable({apis:['setTimeout']})
  const {pointer,controls,key,up,tasks,moves,stops}=teleop(t)
  const forward=controls.keyButton('KeyW')
  const release=pointer('KeyW')
  assert.equal(controls.setSpeeds([.48,.24,.85]),false)
  t.mock.timers.tick(90)
  assert.equal(forward.pressed,true)
  key('KeyW')
  release()
  assert.equal(forward.pressed,true)
  assert.equal(controls.setSpeeds([.48,.24,.85]),false)
  await tasks.shift()()
  up('KeyW')
  assert.equal(forward.pressed,false)
  await tasks.shift()()
  assert.equal(controls.setSpeeds([.48,.24,.85]),true)
  const late=pointer('KeyW')
  controls.click(controls.keyButton('Space'),{})
  late()
  t.mock.timers.tick(200)
  assert.deepEqual(moves.map(m=>m.vx),[.12,0])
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

test('simulation mode requests require permission and a matching state frame before the next Move',async t=>{
  const scope=Vue.effectScope(),calls=[],movable=Vue.ref(false)
  t.after(()=>scope.stop())
  const sport={fsm_id:3,speed_level:1,process_state:0,revision:0}
  const live=Vue.shallowRef({active:true,sport,speed:0,yaw_rate:0,run:'A',revision:8})
  const device=scope.run(()=>useSimulationModes(live,movable,async(op,data)=>{
    calls.push([op,data.command])
    return data.command!=='speed-low'
  }))
  const {key,controls,tasks,moves}=teleop(t,undefined,device)
  key('Digit8')
  assert.deepEqual(calls,[])
  movable.value=true
  key('Digit8')
  await tasks.shift()()
  await Vue.nextTick()
  assert.deepEqual(calls,[['mode','gait-climb']])
  assert.equal(device.selected.value.fsm_id,3)
  key('KeyW')
  assert.equal(tasks.length,0)
  live.value={...live.value,revision:9,sport:{...sport,revision:9,fsm_id:5}}
  await Vue.nextTick()
  assert.equal(device.pending.value,null)
  assert.equal(device.selected.value.fsm_id,5)
  controls.executeCommand(controls.keyButton('Digit9'))
  await tasks.shift()()
  await Vue.nextTick()
  assert.equal(device.failed.value,true)
  assert.equal(device.selected.value.speed_level,1)
  key('KeyW')
  key('Digit6')
  assert.equal(calls.length,2)
  await tasks.shift()()
  assert.deepEqual(moves,[{vx:.12,vy:0,wz:0,down:false}])
})

test('command speed edits stay local and cannot override active motion',async t=>{
  const defaults=[.12,.08,.25], limits=[.4,.2,.6]
  const {controls,key,up,tasks,moves}=teleop(t,{motion:{defaults,limits}})
  assert.deepEqual(controls.speeds.value,defaults)
  const custom=[.34,.17,.51]
  assert.equal(controls.setSpeeds(custom),true)
  custom[0]=.39
  for(const invalid of [[.41,.1,.2],[.2,.21,.2],[.2,.1,.61],[.2,NaN,.2],[.2,0,.2],[.2,.1,'1'],[.2,.1]]){
    assert.equal(controls.setSpeeds(invalid),false)
  }
  await Vue.nextTick()
  assert.equal(tasks.length,0)
  assert.deepEqual(controls.speeds.value,[.34,.17,.51])
  key('KeyW')
  assert.equal(controls.resetSpeeds(),false)
  await tasks.shift()()
  assert.deepEqual(moves[0],{vx:.34,vy:0,wz:0,down:false})
  up('KeyW')
  await tasks.shift()()
  assert.equal(controls.resetSpeeds(),true)
  assert.deepEqual(controls.speeds.value,defaults)
  assert.equal(tasks.length,0)
})

test('simulation rates respect per-axis limits without changing hardware defaults',async t=>{
  const config={motion:{defaults:[.12,.08,.25],limits:[.3,.24,.5]}}
  assert.deepEqual(simulationControlConfig().motion.defaults,[.36,.20,.65])
  const {controls,key,tasks,moves}=teleop(t,simulationControlConfig(config))
  assert.deepEqual(controls.speeds.value,[.3,.20,.5])
  key('KeyQ')
  await tasks.shift()()
  assert.equal(moves[0].vy,.20)
  assert.deepEqual(config.motion.defaults,[.12,.08,.25])
})

test('W/S, Q/E and A/D use independent speed magnitudes, never Z/C or an unarmed command',async t=>{
  const {controls,key,up,tasks,moves,allowed}=teleop(t)
  assert.equal(controls.setSpeeds([.27,.13,.48]),true)
  allowed.value=false
  key('KeyA')
  controls.posture(true)
  allowed.value=true
  for(const code of ['KeyZ','KeyC'])key(code)
  key('KeyD',{repeat:true})
  assert.equal(tasks.length,0)
  for(const code of ['W','S','Q','E','A','D']){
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

test('combined directions normalize translation independently of the chosen turn rate',async t=>{
  const {controls,key,tasks,moves}=teleop(t)
  assert.equal(controls.setSpeeds([.48,.24,.85]),true)
  for(const code of ['KeyW','KeyQ','KeyA'])key(code)
  await tasks.shift()()
  const [{vx,vy,wz}]=moves
  assert.ok(Math.abs(Math.hypot(vx/.48,vy/.24)-1)<1e-8)
  assert.equal(wz,.85)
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
  assert.equal(controls.setSpeeds([.30,.16,.55]),true)
  controls.steer([.5,.25,-.4,0])
  assert.equal(controls.resetSpeeds(),false)
  key('KeyW')
  await tasks.shift()()
  assert.equal(moves[0].vx,.075)
  assert.equal(moves[0].vy,-.08)
  assert.ok(Math.abs(moves[0].wz-.22)<1e-8)
  controls.steer([])
  await tasks.shift()()
  assert.deepEqual(moves[1],{vx:0,vy:0,wz:0,down:false})
})

function patrol(){
  const live=Vue.shallowRef({phase:'running',localized:true,run:'sim',frame:12,revision:4,speed:.2,yaw_rate:0,goal:[2,0,0],completed:1})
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

test('an unmapped scene allows manual driving, without authorizing a route or creating a map',()=>{
  const commands=[]
  const live=Vue.shallowRef({phase:'unmapped',active:true,run:'empty',frame:6,speed:0,yaw_rate:0})
  const access=useSimulationControl({live,online:Vue.ref(true),act:f=>f(),send:op=>commands.push(op),clear:()=>false})
  assert.equal(access.canSave.value,false)
  assert.equal(access.canEnable.value,true)
  access.enable()
  assert.equal(access.movable.value,true)
  assert.deepEqual(commands,[])
  access.stop()
  assert.equal(access.movable.value,false)
  assert.deepEqual(commands,['pause'])
})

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
