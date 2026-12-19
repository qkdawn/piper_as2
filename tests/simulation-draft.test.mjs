import test from 'node:test'
import assert from 'node:assert/strict'
import {nextTick} from '../frontend/node_modules/vue/index.mjs'
import {useSimulationDraft,fromPlace} from '../frontend/src/simulation/useSimulationDraft.js'
import {arena,sceneTargets} from '../frontend/src/simulation/scenes.js'

const defaults=sceneTargets(arena)

test('executor restore preserves free headings, order and loop count when matching a preview',()=>{
  const draft=useSimulationDraft(defaults)
  const task={waypoints:[[1,2,.42],[3,4,Math.PI/2]],auto_yaw:[true,false],loops:3}
  draft.restoreTask(task)
  assert.equal(draft.total.value,6)
  assert.deepEqual(draft.planTarget(),{waypoints:[{x:1,y:2,yaw:null},{x:3,y:4,yaw:90}],loops:3})
  assert.equal(draft.matchesTask(task),true)
  assert.equal(draft.matchesTask({...task,loops:2}),false)
  assert.equal(draft.matchesTask({...task,auto_yaw:[false,false]}),false)
  assert.equal(draft.matchesTask({...task,waypoints:[...task.waypoints].reverse()}),false)
  assert.equal(task.waypoints[0][2],.42)
})

test('reopening the draft keeps point IDs locally, map reset clears route and selection',async()=>{
  const saved=useSimulationDraft(defaults)
  saved.select(fromPlace({x:1,y:2,yaw:45,pointId:'door'}))
  await nextTick()
  saved.edit.route='tour'
  const draft=useSimulationDraft(defaults,{...saved.edit})
  assert.equal(draft.edit.yaw,45)
  assert.equal(draft.places.value[0].pointId,'door')
  assert.deepEqual(draft.planTarget(),{x:1,y:2,yaw:45})
  assert.equal(draft.reset(sceneTargets({geometry:true})),true)
  assert.deepEqual(draft.planTarget(),{x:0,y:0,yaw:0})
  assert.equal(draft.edit.route,null)
  assert.equal(draft.edit.yaw,0)
  assert.equal(saved.edit.route,'tour')
  assert.equal(draft.reset(defaults),false)
})

test('single free goal stays distinct from an explicit zero; scan planner uses its own goal',async()=>{
  const draft=useSimulationDraft(defaults)
  const task={goal:[1,2,0],auto_yaw:[true]}
  draft.restoreTask(task)
  await nextTick()
  assert.equal(draft.edit.yaw,'')
  assert.equal(draft.matchesTask(task),true)
  assert.equal(draft.matchesTask({goal:task.goal}),false)
  assert.equal(draft.matchesTask({scanPlanner:true,goal:[0,0,0]}),true)
})
