import {test} from 'node:test'
import assert from 'node:assert/strict'
import {missionHistory,plannedPath} from '../frontend/src/services/missionHistory.js'

const binding={kind:'scene',id:'arena',name:'室内',frame:'map',version:'a'.repeat(64)}
const seed={run:'one',mapFrame:'map',mapId:binding.version,active:true,phase:'preview',
  completed:0,pose:[0,0,0],truth:[7,7,0],waypoints:[[1,0,0],[2,0,0]]}
function setup(){
  const results=[]
  const mission=missionHistory(async entry=>{results.push(entry);return {id:'result'}},()=>{})
  mission.begin(seed,binding,{name:'两圈',id:'route'},4)
  return {mission,results}
}

test('one result covers paused/manual segments and explicit resumes across patrol loops',()=>{
  const {mission,results}=setup()
  const mid={...seed,phase:'paused',completed:1,pose:[1,0,0]}
  mission.observe(mid)
  mission.observe({...mid,phase:'manual',pose:[1,1,0]})
  mission.begin(mid,binding,null,2)
  mission.observe({...mid,phase:'planning',completed:2,pose:[2,0,0]})
  mission.observe({...mid,phase:'running',completed:3,pose:[1,0,0]})
  mission.observe({...mid,phase:'arrived',completed:4,pose:[2,0,0]})
  mission.finish('interrupted')
  assert.equal(results.length,1)
  const [entry]=results
  assert.equal(entry.routeId,'route')
  assert.equal(entry.total,4)
  assert.equal(entry.completed,4)
  assert.deepEqual(entry.track,[[0,0],[1,0],[1,1],[2,0],[1,0],[2,0]])
})

test('trajectory never crosses a different run, map revision or frame',()=>{
  for(const patch of [{mapId:'b'.repeat(64)},{mapFrame:'odom'},{run:'two'}]){
    const {mission,results}=setup()
    mission.observe({...seed,...patch,phase:'arrived',pose:[8,9,0]})
    assert.equal(results[0].status,'interrupted')
    assert.deepEqual(results[0].track,[[0,0]])
  }
})

test('history preserves initial plan and linked archive, with task-local measured deltas',async()=>{
  const results=[],reports=[]
  const history=missionHistory(async r=>{results.push(r);return {}},r=>reports.push(r))
  const plan=[[0,0],[2,0]]
  history.begin({...seed,path:plan,t:3,travel:10,speed:0,uncertainty:.07,contacts:4},binding,null,2,'invalid')
  plan[1][0]=99
  history.observe({...seed,phase:'running',path:[[1,0]],t:4,travel:11,speed:.43,contacts:6,
    uncertainty:.05,pose:[1,0,0]},'sim-'+'a'.repeat(32))
  history.observe({...seed,phase:'arrived',t:8,travel:12,speed:0,contacts:6,pose:[2,0,0]},'sim-'+'b'.repeat(32))
  const [run]=results
  assert.deepEqual(run.plan,[[0,0],[2,0]])
  assert.deepEqual(run.telemetry,[[0,0,.07,0],[1,.43,.05,2],[5,0,null,2]])
  assert.equal(run.source,'sim-'+'a'.repeat(32))
  assert.equal(run.travel,2)
  await Promise.resolve()
  assert.equal(reports[0].travel,run.travel)
  assert.equal(run.speedMax,.43)
  assert.equal(run.uncertaintyMax,.07)
  assert.equal(run.contacts,2)
})

test('decimation keeps the same positions and measurements, missing values are not zeroes',()=>{
  const {mission,results}=setup()
  for(let n=1;n<=4120;n++)mission.observe({...seed,phase:'running',speed:n*.001,pose:[n,0,0]})
  mission.finish('interrupted')
  const [run]=results
  assert.ok(run.track.length<=4096)
  assert.equal(run.track.length,run.telemetry.length)
  assert.ok(run.track.slice(1).every(([x],i)=>x*.001===run.telemetry[i+1][1]))
  assert.deepEqual(run.telemetry[0],[null,null,null,null])
  assert.equal(run.contacts,undefined)
  const plan=plannedPath(Array.from({length:5000},(_,i)=>[0,i]))
  assert.equal(plan.length,4096)
  assert.deepEqual(plan.at(-1),[0,4999])
})

test('overlapping command windows preserve stopped samples and flag gaps',()=>{
  const {mission,results}=setup()
  const commands=[[0,'nav',0,.3,0],[.1,'actual',0,0,0],[.2,'actual',0,0,0]]
  const frame={...seed,phase:'running',commands:commands.slice(0,2),commandCount:2,evaluation:{controlHz:null}}
  mission.observe(frame)
  mission.observe(frame)
  mission.observe({...frame,commands:commands.slice(1),commandCount:3})
  mission.observe({...frame,commands:[],commandCount:5,phase:'arrived'})
  assert.deepEqual(results[0].commands,commands)
  assert.equal(results[0].truncated,true)
  assert.equal(results[0].evaluation.controlHz,null)
})

test('nearby stops keep the original poses, loop and outcome across resume',()=>{
  const {mission,results}=setup()
  const a={loop:1,station:2,goal:[2,0],actual:[1.96,0],distance:.04,reason:'目标附近可达'}
  const b={...a,loop:2,actual:[2.03,0]}
  const paused={...seed,phase:'paused',completed:2,nearby:[a]}
  mission.observe(paused)
  mission.begin(paused,binding,null,4)
  mission.observe({...seed,phase:'arrived',completed:4,nearby:[a,b]})
  assert.equal(results.length,1)
  assert.equal(results[0].status,'completed')
  assert.deepEqual(results[0].nearby,[a,b])
  a.goal[0]=9
  assert.deepEqual(results[0].nearby[0].goal,[2,0])
})

test('a later failure keeps the nearby stop without claiming task completion',()=>{
  const {mission,results}=setup()
  const stop={loop:1,station:1,goal:[1,0],actual:[.95,0],distance:.05,reason:'附近停靠'}
  mission.observe({...seed,phase:'running',completed:1,nearby:[stop]})
  mission.observe({...seed,phase:'blocked',completed:1})
  assert.equal(results[0].status,'blocked')
  assert.deepEqual(results[0].nearby,[stop])
})
