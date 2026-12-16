import {test} from 'node:test'
import assert from 'node:assert/strict'
import {arena,elevations,sceneFor,sceneTargets} from '../frontend/src/services/scenes.js'
import {attitude} from '../frontend/src/renderers/terrain.js'
import {Vector3} from '../frontend/node_modules/three/build/three.module.js'
import {shallowRef} from '../frontend/node_modules/vue/index.mjs'
import {switchPlan,switchReady} from '../frontend/src/services/simulationSwitch.js'
import {useSimulationControl} from '../frontend/src/composables/useSimulationControl.js'

test('mine selections use the matching scene version and scene-local mission examples',()=>{
  const mine={id:'sample',version:'v2',goal:[6,-.5,-10],patrol:[[2.5,-.2],[6,-.5]]}
  const entries=[arena,mine]
  assert.equal(sceneFor(entries,{}),arena)
  assert.equal(sceneFor(entries,{scene:'sample',sceneVersion:'v1'}),undefined)
  assert.equal(sceneFor(entries,{scene:'sample',sceneVersion:'v2'}),mine)
  const {selected,preset,example}=sceneTargets(mine)
  assert.equal(preset,'6,-0.5,-10')
  assert.deepEqual(selected,[6,-.5,-Math.PI/18])
  assert.deepEqual(example,[[2.5,-.2,null],[6,-.5,null]])
  assert.equal(sceneTargets(arena).preset,'5,0,90')
})

test('scene height samples are centred, positive north and ignore missing terrain',()=>{
  const grid={x:-1,y:-2,w:3,h:2,res:.5}
  const cells=new Float32Array([1,3,NaN,5,7,NaN])
  const floor=elevations(grid,cells.buffer)
  assert.equal(floor(-.75,-1.75),1)
  assert.equal(floor(-.25,-1.25),7)
  assert.equal(floor(-.5,-1.5),4)
  assert.equal(floor(0,-1.5),5)
  assert.equal(floor(.25,-1.5),undefined)
  assert.equal(floor(-5,-9),undefined)
  assert.throws(()=>elevations(grid,new ArrayBuffer(3)))
})

test('the rendered base follows the terrain normal and preserves horizontal yaw',()=>{
  for(const [yaw,dx,dy] of [[0,.1,.12],[-2,.4,0],[1.57,0,-.5],[Math.PI,0,0]]){
    const q=attitude(yaw,dx,dy)
    const up=new Vector3(0,0,1).applyQuaternion(q)
    const forward=new Vector3(1,0,0).applyQuaternion(q)
    assert.ok(up.distanceTo(new Vector3(-dx,-dy,1).normalize())<1e-10)
    assert.ok(Math.abs(Math.atan2(forward.y,forward.x)-yaw)<1e-10)
  }
})

test('manual mapping brakes before saving and never transfers a grant to navigation',async()=>{
  const live=shallowRef({phase:'mapping',run:'mine',frame:1,revision:1,manualMapping:true})
  const tasks=[],ops=[]
  const control=useSimulationControl({live,online:shallowRef(true),fail:assert.fail,clear:()=>{},
    act:task=>tasks.push(task),send:async op=>{ops.push(op);live.value.revision++;return true}})
  function frame(patch){
    live.value={...live.value,frame:live.value.frame+1,...patch}
    control.observe()
  }
  assert.equal(control.canEnable.value,false)
  assert.equal(control.canSave.value,false)
  frame({map:{},speed:0,yaw_rate:0})
  control.enable()
  assert.ok(control.movable.value)
  control.stop(false)
  await tasks.shift()()
  frame({speed:0})
  assert.ok(control.movable.value)
  control.save()
  assert.equal(control.movable.value,false)
  await tasks.shift()()
  frame({speed:.04})
  assert.equal(tasks.length,0)
  frame({speed:.01})
  await tasks.shift()()
  assert.deepEqual(ops,['pause','pause','save_map'])
  assert.equal(control.canEnable.value,false)
  frame({manualMapping:false})
  assert.equal(control.canEnable.value,false)
  frame({manualMapping:true})
  assert.ok(control.canSave.value)
  assert.equal(control.movable.value,false)
  control.save()
  await tasks.shift()()
  frame({})
  await tasks.shift()()
  frame({phase:'ready'})
  assert.equal(control.movable.value,false)
  assert.ok(control.canEnable.value)
})

test('switching a map cancels the task and waits for fresh, stationary feedback on that map',()=>{
  const map={mapId:'new',name:'新版本'}
  const s={run:'here',revision:7,frame:18,active:true,phase:'ready',mapId:'old',speed:0,yaw_rate:0}
  assert.equal(switchPlan(map,s,{}).prompt,undefined)
  for(const phase of ['running','paused','preview','blocked']){
    const plan=switchPlan(map,{...s,phase,goal:[1,2,0]}, {})
    assert.equal(plan.op,'cancel')
    assert.match(plan.prompt.effects,/结束当前导航/)
  }
  const ticket={...s,op:'cancel'}
  const fresh={...s,frame:19}
  assert.equal(switchReady(ticket,s),false)
  assert.equal(switchReady(ticket,{...fresh,phase:'paused'}),false)
  assert.equal(switchReady(ticket,{...fresh,speed:.1}),false)
  assert.equal(switchReady(ticket,{...fresh,cmd:[0,.2,0]}),false)
  assert.equal(switchReady(ticket,fresh),true)
  for(const change of [{run:'other'},{revision:8},{mapId:'unrelated'}])
    assert.throws(()=>switchReady(ticket,{...fresh,...change}),/重新选择/)
})

test('changing scene needs a confirmed shutdown, including during capture',()=>{
  const s={active:true,phase:'mapping',run:'here',revision:2}
  const target={scene:'arena',name:'室内实验场'}
  const plan=switchPlan(target,s,{recording:true})
  assert.equal(plan.op,'shutdown')
  assert.match(plan.prompt.effects,/放弃.*建图.*结束录制.*结束当前仿真/)
  const ticket={...s,op:plan.op}
  assert.equal(switchReady(ticket,{...s,phase:'stopping'}),false)
  const idle={...s,active:false,phase:'offline'}
  assert.equal(switchReady(ticket,idle),true)
  assert.equal(switchPlan(target,idle,{}).prompt,undefined)
})
