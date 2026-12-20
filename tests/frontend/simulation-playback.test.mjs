import test from 'node:test'
import assert from 'node:assert/strict'
import {poseStream} from '../../frontend/shared/renderers/world.js'
import {posture,sample} from '../../frontend/shared/renderers/gait.js'
import {effectScope,shallowReactive} from 'vue'
import {useSimulationPlayback} from '../../frontend/simulation/evaluation/useSimulationPlayback.js'

function player(t){
  const scope=effectScope()
  t.after(()=>scope.stop())
  const session=shallowReactive({live:{phase:'paused',id:'a',scene:'hall',map:{}},shown:{}})
  let starts=0
  const playback=scope.run(()=>useSimulationPlayback(session,{
    signal:new AbortController().signal,capture:{value:false},mine:{value:false},onStart(){starts++}
  }))
  return {session,playback,starts:()=>starts}
}

test('live rendering ignores duplicate polls and resets gait on restart',t=>{
  const {session,playback}=player(t)
  const first=session.live={...session.live,run:1,frame:1,t:1,truth:[0,0,0]}
  playback.showLive()
  session.live={...first,age:1}
  playback.showLive()
  assert.equal(session.shown,first)
  session.live={phase:'ready',run:2,frame:1,t:1.1,truth:[5,0,0]}
  playback.showLive()
  assert.equal(session.shown.motion.vx,0)
  assert.equal(session.shown,session.live)
})

test('clip keeps its map, seeks relative to its first frame and yields to live motion',t=>{
  const {playback:p,session,starts}=player(t)
  p.remember({elapsed:8,map:session.live.map},true)
  p.remember({elapsed:10},false)
  assert.ok(p.canReplayClip)
  p.playClip()
  assert.equal(starts(),1)
  assert.equal(p.frame.elapsed,0)
  p.seek(1,false)
  assert.equal(p.duration,2)
  assert.ok(p.ended)
  assert.equal(p.frame.map,session.live.map)
  session.live={active:true,phase:'running'}
  p.showLive()
  assert.notEqual(session.shown,session.live)
  assert.ok(p.interrupted)
  p.leave()
  assert.equal(session.shown,session.live)
  assert.equal(p.replaying,false)
  assert.equal(p.canReplayClip,false)
})

test('survey and navigation share one timeline; changing map invalidates the demo',async t=>{
  const {playback:p,session}=player(t)
  const get=t.mock.method(globalThis,'fetch',async()=>({ok:true,json:async()=>({
    id:'a',survey:[{t:20,phase:'mapping',map:{}}],frames:[{t:50,phase:'running'}]
  })}))
  await p.playDemo()
  assert.equal(p.navStart,1)
  assert.equal(p.frame.phase,'running')
  assert.ok(Math.abs(p.frame.elapsed-.4)<1e-9)
  p.leave()
  await p.playDemo()
  assert.equal(get.mock.callCount(),1)
  session.live={...session.live,id:'b'}
  p.observeMap()
  assert.equal(p.replaying,false)
  await assert.rejects(p.playDemo(),/不匹配/)
  assert.equal(get.mock.callCount(),2)
})

test('reset while loading cannot restore a recording from an old scene',async t=>{
  const {playback:p,starts}=player(t)
  t.mock.method(globalThis,'fetch',async()=>({ok:true,json:async()=>({id:'a',frames:[{t:1}]})}))
  const pending=p.playDemo()
  p.reset()
  await pending
  assert.equal(starts(),0)
  assert.equal(p.replaying,false)
  assert.equal(p.loading,null)
})

test('same-time control receipts preserve gait and do not restart a blend',()=>{
  const stream=poseStream()
  const start={t:0,truth:[0,0,3.13],velocity:[.36,0,0]}
  const end={t:.1,truth:[.036,0,-3.13],velocity:start.velocity}
  sample(start)
  sample(end,start)
  const receipt={...end,motion:undefined,revision:2}
  sample(receipt,end)
  assert.deepEqual(posture(receipt),posture(end))
  stream.push(start,0)
  stream.push(end,100)
  stream.push(receipt,160)
  const mid=stream.at(165)
  assert.ok(Math.abs(mid.truth[2]-Math.PI)<1e-6)
  assert.ok(Math.abs(mid.truth[0]-.018)<1e-6)
  assert.ok(stream.at(280).truth[0]>stream.at(240).truth[0])
  assert.equal(stream.at(310).moving,false)
  assert.equal(stream.at(310).truth[0],end.truth[0])
})

test('measured joints and body blend from the displayed pose, never past the last sample',()=>{
  const stream=poseStream()
  const frame=x=>({t:x/10,truth:[x,0,0],position_m:[x,0,.35],angles:Array(12).fill(x),
    quaternion_wxyz:[Math.cos(x/2),0,0,Math.sin(x/2)]})
  stream.push(frame(0),0)
  stream.push(frame(1),100)
  const mid=stream.at(165)
  assert.equal(mid.position[0],.5)
  assert.deepEqual(mid.joints,Array(12).fill(.5))
  assert.ok(Math.abs(mid.orientation.w-Math.cos(.25))<1e-6)
  stream.push(frame(2),165)
  assert.deepEqual(stream.at(165).position,mid.position)
  assert.deepEqual(stream.at(500).position,[2,0,.35])
  stream.push(frame(1),510)
  assert.equal(stream.at(510).position[0],1)
  stream.push({...frame(3),run:2},520)
  assert.equal(stream.at(520).position[0],3)
})
