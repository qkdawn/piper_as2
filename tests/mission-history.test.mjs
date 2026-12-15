import {test} from 'node:test'
import assert from 'node:assert/strict'
import {missionHistory} from '../frontend/src/services/missionHistory.js'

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
