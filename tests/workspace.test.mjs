import test from 'node:test'
import assert from 'node:assert/strict'
import {workspaceLinks, workspaceRoute} from '../frontend/src/services/workspaceRoutes.js'
import {create} from '../frontend/src/services/planner.js'
import {draftKey, readDraft, planPatrol, patrolTracker, manualStep} from '../frontend/src/services/patrol.js'

const map={width:28,height:28,resolution:.1,origin:[0,0],pixels:new Uint8Array(28*28).fill(254),version:'v1'}
const point=(x,y,a=null,action='arrive')=>({i:x+y*map.width,a,action})

test('capture has two work pages, historical maps stay under data and old bookmarks still open',()=>{
  for(const env of ['real','sim']) {
    const query={replay:'latest',env}
    for(const [suffix,active] of Object.entries({'':'replay','/my-map':'replay','/live':'collect',
      '/onboard':'collect','/offline/recording':'collect','/plan/office':'map'})){
      assert.deepEqual(workspaceRoute({name:'data',query,hash:'#map'+suffix}),{env,page:'map',active})
    }
  }
})

test('all four destinations keep the active environment, including site rehearsals',()=>{
  for(const env of ['real','sim'])for(const site of [false,true]){
    const links=workspaceLinks(env,false,'office',site)
    for(const active of ['operate','collect','map','replay']){
      const {pathname:path,searchParams,hash}=new URL(links[active],'http://localhost')
      const name=path==='/real'?'driving':path==='/simulation'?'navigation':'data'
      const route=workspaceRoute({name,path,query:Object.fromEntries(searchParams),hash})
      assert.deepEqual([route.env,route.active],[env,active])
    }
  }
  const real=workspaceLinks('real',true,'walk',false)
  assert.equal(real.operate,'http://127.0.0.1:8765/real')
  assert.equal(real.map,'/?replay=latest#map/plan/walk')
})

test('a saved task cannot migrate to an unverified or different map frame',()=>{
  const saved={key:draftKey(map),start:point(10,10),goals:[point(17,17,8,'wait')],patrol:false,pad:3}
  const raw=JSON.stringify(saved)
  assert.deepEqual(readDraft(raw,map),saved)
  for(const change of [{version:''},{version:'v2'},{origin:[1,2]},{resolution:.05}])
    assert.equal(readDraft(raw,{...map,...change}),null)
  for(const goal of [point(9,9,32),point(4,28),point(3,4,null,'other')])
    assert.equal(readDraft(JSON.stringify({...saved,goals:[goal]}),map),null)
})

test('each arrival retains its heading, observes the dwell and visits the next goal once',()=>{
  const p=create(map,.03)
  const goals=[point(13,12,8,'wait'),point(13,16,null,'snapshot')]
  const route=planPatrol(p,point(8,12,0),goals)
  assert.equal(route.path[route.stops[0].index].a,8)
  const tracker=patrolTracker(p,route)
  let state=tracker.snapshot()
  for(let i=0;i<400&&!state.completed;i++)state=tracker.tick(.05)
  assert.equal(state.wait,5)
  const arrival=state.index
  for(let i=0;i<99;i++)state=tracker.tick(.05)
  assert.equal(state.index,arrival)
  assert.equal(state.completed,1)
  for(let i=0;i<400&&!state.done;i++)state=tracker.tick(.05)
  assert.equal(state.completed,2)
  assert.equal(state.done,true)
  assert.deepEqual(state.xy,p.world(goals[1].i))
  assert.equal(planPatrol(p,point(8,12),[goals[0],point(0,0)]).path.length,0)
})

test('takeover follows swept grid edges and cannot move through a wall',()=>{
  const p=create(map,.03)
  const start=point(10,12,0)
  const forward={vx:.3,vy:0,wz:0}
  let pos=manualStep(p,start,forward)
  assert.equal(pos.i,start.i+1)
  const turn=manualStep(p,pos,{...forward,vx:0,wz:-.3})
  assert.equal(turn.a,31)
  for(let i=0;i<map.width;i++){
    const next=manualStep(p,pos,forward)
    if(!next)break
    pos=next
  }
  assert.ok(pos.i%map.width<map.width-3)
  assert.equal(manualStep(p,pos,forward),null)
})
