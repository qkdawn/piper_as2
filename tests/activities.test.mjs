import assert from 'node:assert/strict'
import {test} from 'node:test'
import {simulationActivity,liveActivity,loadActivities} from '../frontend/src/services/activities.js'

const scene={id:'arena',name:'室内实验场'}
const seed={phase:'ready',run:'one',scene:scene.id,active:true,frame:1,travel:3,contacts:5,
  mapId:'1'.repeat(64),mapFrame:'map',localized:true,pose:[0,0,1],truth:[30,70,0]}

test('a manual session requires accepted motion, and closing twice writes once',()=>{
  const rows=[]
  const real=liveActivity(entry=>rows.push(entry))
  real.finish()
  assert.equal(rows.length,0)
  real.accepted()
  real.accepted()
  real.finish(true)
  real.finish()
  assert.equal(rows.length,1)
  assert.equal(rows[0].status,'interrupted')
  assert.equal(rows[0].origin,'real')
  assert.equal(rows[0].travel,undefined)
  assert.equal(rows[0].speedMax,undefined)
})

test('opening data waits for an in-flight write, but control release never waits',async t=>{
  globalThis.location={pathname:'/real'}
  t.after(()=>{delete globalThis.location})
  const sent=[]
  let acknowledge
  t.mock.method(globalThis,'fetch',(url,{method})=>{
    assert.equal(url,'/sensors/activities')
    if(method==='POST'){
      sent.push('record')
      return new Promise(resolve=>{acknowledge=()=>resolve(Response.json({}))})
    }
    sent.push('read')
    return Promise.resolve(Response.json({items:[]}))
  })
  const log=liveActivity()
  log.accepted()
  assert.equal(log.finish(),undefined)
  globalThis.location.pathname='/sensors/'
  const rows=loadActivities()
  assert.deepEqual(sent,['record'])
  acknowledge()
  await rows
  assert.deepEqual(sent,['record','read'])
})

test('read-only telemetry and reset do not emit manual or mapping summaries',()=>{
  const log=simulationActivity(()=>assert.fail('unexpected write'))
  log.observe({...seed,phase:'mapping'},scene)
  log.observe(seed,scene)
  log.accepted('drive',{vx:0,vy:0,wz:0},seed,scene)
  log.accepted('launch',{},seed,scene)
  log.observe(seed,scene)
  log.accepted('go',{},seed,scene)
  log.observe({...seed,phase:'running'},scene)
  log.close()
})

test('motion metrics use measured deltas and never splice trajectories across maps',()=>{
  const rows=[], source='sim-'+'a'.repeat(32)
  const log=simulationActivity(row=>rows.push(row))
  log.accepted('drive',{vx:.5},seed,scene)
  for(let x=1;x<=300;x++)log.observe({...seed,travel:3+x,speed:.2,pose:[x,3,0],contacts:6},scene,source)
  log.observe({...seed,mapId:'2'.repeat(64),pose:[999,999,0]},scene)
  log.close()
  assert.equal(rows.length,1)
  const [row]=rows
  assert.equal(row.source,source)
  assert.equal(row.travel,300)
  assert.equal(row.contacts,1)
  assert.equal(row.speedMax,.2)
  assert.equal(row.status,'interrupted')
  assert.deepEqual(row.track.at(-1),[300,3])
  assert.deepEqual(row.track[0],[0,0])
  assert.ok(row.track.length<=128)
})

test('a survey spans page switches and is linked only to its new map',()=>{
  const records=[]
  const log=simulationActivity(row=>records.push(row))
  log.accepted('rebuild',{},seed,scene)
  const survey={...seed,phase:'mapping',mapId:null,map:{res:.05}}
  log.observe(survey,scene)
  log.leave()
  log.observe({...survey,phase:'localizing'},scene)
  assert.deepEqual(records,[])
  log.observe({...seed,mapId:'3'.repeat(64)},scene)
  assert.equal(records.length,1)
  assert.equal(records[0].version,'3'.repeat(64))
  assert.equal(records[0].resolution,.05)
  assert.equal(records[0].status,'completed')
  assert.equal(records[0].track,undefined)
})

test('a pause acknowledgement alone does not finalize motion statistics',()=>{
  const records=[]
  const log=simulationActivity(row=>records.push(row))
  log.accepted('drive',{vx:.4},seed,scene)
  log.accepted('pause',{},seed,scene)
  log.observe({...seed,speed:.4,yaw_rate:.1,travel:3.4},scene)
  log.observe({...seed,speed:0,yaw_rate:.1,travel:3.5},scene)
  assert.equal(records.length,0)
  log.observe({...seed,speed:0,yaw_rate:0,travel:3.5},scene)
  assert.equal(records[0].travel,.5)
  assert.equal(records[0].speedMax,.4)
  assert.equal(records[0].status,'completed')
})
