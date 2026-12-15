import test from 'node:test'
import assert from 'node:assert/strict'
import {create} from '../frontend/src/services/planner.js'
import {gridTarget,gridPlace,planPatrol,patrolTracker,readDraft,draftKey} from '../frontend/src/services/patrol.js'
import {gridView} from '../frontend/src/renderers/gridView.js'

const map={width:32,height:24,resolution:.1,origin:[-2.1,3.4],pixels:new Uint8Array(768).fill(254),
  id:'office',frame:'map',version:'b'.repeat(64)}
const station=(x,y,a=null,action='arrive')=>({i:x+map.width*y,a,action})
const start=station(8,12,0)
const goals=[station(11,12,0,'wait'),station(14,12,null,'snapshot')]

test('grid patrols round-trip map poses, reject mismatched frame, invalid loops and off-map coordinates',()=>{
  for(const a of [null,0,16,17,31]){
    const point=station(12,13,a,'snapshot')
    assert.deepEqual(gridTarget(map,gridPlace(map,point)),point)
  }
  const raw={key:draftKey(map),start,goals,patrol:true,loops:3,pad:3}
  assert.deepEqual(readDraft(JSON.stringify(raw),map),raw)
  for(const change of [{frame:'odom'},{id:'other'}])
    assert.equal(readDraft(JSON.stringify(raw),{...map,...change}),null)
  for(const loops of [0,-1,9,1.5,'2'])
    assert.equal(readDraft(JSON.stringify({...raw,loops}),map),null)
  for(const invalid of [{x:1.11},{y:3.39},{yaw:181},{action:'dwell'}])
    assert.throws(()=>gridTarget(map,{...gridPlace(map,start),...invalid}))
})

test('orthographic grid view picks the same cells while panning, following and zooming',()=>{
  for(const space of [false,true])for(const zoom of [.6,1,3.25,12]){
    const view=gridView(map,821,637,[7.25,8.5],zoom,space)
    for(const i of [0,144,546,767]){
      const [col,row]=view.floor(...view.cell(i))
      assert.equal(Math.floor(col)+map.width*Math.floor(row),i)
      assert.ok(Math.hypot(...view.cell(i).map((x,k)=>x-view.world(gridPlaceXY(i))[k]))<1e-9)
    }
  }
  function gridPlaceXY(i){const {x,y}=gridPlace(map,{i,a:null});return [x,y]}
})

test('loop planning retains heading, dwell actions and only unfinished visits after manual parking',()=>{
  const p=create(map,.03)
  const route=planPatrol(p,start,goals,3)
  assert.deepEqual(route.stops.map(s=>s.action),['wait','snapshot','wait','snapshot','wait','snapshot'])
  for(const i of [0,2,4])assert.equal(route.path[route.stops[i].index].a,0)
  const resumed=planPatrol(p,{...station(14,12,0),manual:true},goals,3,3)
  assert.deepEqual(resumed.stops.map(s=>s.action),['snapshot','wait','snapshot'])
  const tracker=patrolTracker(p,resumed)
  let sample=tracker.tick(.05)
  assert.equal(sample.completed,1)
  let waited=0
  for(let i=0;i<500&&!sample.done;i++){
    sample=tracker.tick(.05)
    if(sample.wait>0)waited++
  }
  assert.ok(waited>=100)
  assert.equal(sample.completed,3)
  assert.equal(sample.done,true)
  assert.deepEqual(sample.xy,p.world(goals[1].i))
  assert.equal(planPatrol(p,start,goals,9).path.length,0)
})
