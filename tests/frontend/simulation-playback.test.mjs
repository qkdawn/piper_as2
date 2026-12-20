import test from 'node:test'
import assert from 'node:assert/strict'
import {effectScope,shallowReactive} from '../../frontend/node_modules/vue/index.mjs'
import {useSimulationPlayback} from '../../frontend/src/simulation/evaluation/useSimulationPlayback.js'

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
