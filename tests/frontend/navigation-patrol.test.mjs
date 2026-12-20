import {workspaceLinks, workspaceRoute, patrolMap, patrolGrid} from '../../frontend/src/app/workspaceRoutes.js'
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {startPatrol} from '../../frontend/src/navigation/patrol/livePatrol.js'
import {sameBinding} from '../../frontend/src/navigation/patrol/patrolStore.js'

test('only valid bindings for the same map revision match, independent of name',()=>{
  const map={kind:'grid',id:'hall',frame:'map',version:'a'.repeat(64)}
  assert.ok(sameBinding(map,{...map,name:'renamed'}))
  for(const change of [{kind:'scene'},{id:'lab'},{frame:'odom'},{version:'b'.repeat(64)}])
    assert.equal(sameBinding(map,{...map,...change}),false)
  const invalid={...map,version:''}
  assert.equal(sameBinding(invalid,invalid),false)
})

test('live commands distinguish zero from free heading and omit defaults',()=>{
  const points=[[1,2,''],[3,4,null],[5,6,'0'],[7,8,'-90']]
  const pose=[2,3,1]
  assert.deepEqual(startPatrol('hall',points,1,{pose}),{
    op:'start',mapId:'hall',waypoints:[[1,2,null],[3,4,null],[5,6,0],[7,8,-Math.PI/2]]
  })
  const command=startPatrol('hall',points,9,{returnHome:true,pose})
  assert.equal(command.loops,9)
  assert.deepEqual(command.returnPose,pose)
})

test('reject invalid live drafts before sending',()=>{
  const points=[[1,2,null]]
  for(const loops of [0,-1,1.5])assert.throws(()=>startPatrol('hall',points,loops,{}),/圈数/)
  assert.throws(()=>startPatrol('hall',points,1,{returnHome:true}),/定位/)
  assert.throws(()=>startPatrol('hall',[],1,{}),/巡检点/)
  for(const p of [[1,NaN,null],[1,2,'x']])assert.throws(()=>startPatrol('hall',[p],1,{}),/坐标/)
})

test('navigation links select the executor without sending a task',()=>{
  const real=workspaceLinks('real',false)
  const sim=workspaceLinks('sim',false)
  assert.equal(real.map,'/real#patrol')
  assert.equal(sim.map,'/simulation#nav')
  assert.equal(patrolMap(real,'hall #1'),'/real?mapId=hall%20%231#patrol')
  assert.equal(patrolMap(workspaceLinks('real',true),'hall'),'http://127.0.0.1:8765/real?mapId=hall#patrol')
  assert.ok(patrolGrid({id:'walk',mode:'reference'}))
  for(const m of [{source:'sim-recording'},{simulation:true},{mode:'slam'},{mode:'pcd'},{hasGrid:false}])
    assert.equal(patrolGrid(m),false)
})

test('navigation shares one workspace while the URL selects the executor',()=>{
  const real={env:'real',page:'patrol',active:'map'}
  const sim={...real,env:'sim'}
  assert.deepEqual(workspaceRoute({name:'driving',hash:'#patrol',query:{env:'sim'}}),real)
  assert.deepEqual(workspaceRoute({name:'navigation',hash:'#nav',query:{env:'real'}}),sim)
  assert.deepEqual(workspaceRoute({name:'navigation',path:'/lab',query:{}}),sim)
  for(const standalone of [false,true]){
    for(const {env,active} of [real,sim]){
      const url=new URL(workspaceLinks(env,standalone)[active],'http://localhost')
      assert.equal(url.search,'')
      assert.equal(url.pathname+url.hash,env==='real'?'/real#patrol':'/simulation#nav')
    }
  }
})

test('driving, simulation capture and physics keep their own surfaces',()=>{
  assert.deepEqual(workspaceRoute({name:'driving',query:{env:'sim'}}),
    {env:'real',page:'driving',active:'operate'})
  const route={name:'navigation',path:'/simulation',query:{}}
  assert.deepEqual(workspaceRoute(route),{env:'sim',page:'navigation',active:'operate'})
  assert.deepEqual(workspaceRoute({...route,hash:'#capture'}),{env:'sim',page:'navigation',active:'collect'})
  assert.deepEqual(workspaceRoute({...route,hash:'#nav',query:{mode:'mujoco'}}),
    {env:'sim',page:'physics',active:'operate'})
})
