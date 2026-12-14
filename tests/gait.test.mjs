import test from 'node:test'
import assert from 'node:assert/strict'
import {posture,sample,solve} from '../frontend/src/renderers/gait.js'

test('IK reconstructs both sides of AS2 at stance and swing',()=>{
  for(const side of [-1,1]){
    for(const [x,y,z] of [[0,side*.1054,-.311],[.09,side*.17,-.23],[-.06,side*.07,-.25]]){
      const [hip,thigh,knee]=solve(x,y,z,side)
      const depth=.212*Math.cos(thigh)+.21344*Math.cos(thigh+knee)
      assert.ok(Math.abs(x+.212*Math.sin(thigh)+.21344*Math.sin(thigh+knee))<1e-6)
      assert.ok(Math.abs(y-side*.1054*Math.cos(hip)-depth*Math.sin(hip))<1e-6)
      assert.ok(Math.abs(z-side*.1054*Math.sin(hip)+depth*Math.cos(hip))<1e-6)
    }
  }
})
test('trot moves diagonal pairs and returns to stance',()=>{
  const idle={truth:[0,0,0],t:0}
  const moving={truth:[.06,0,0],t:.1}
  const stop={truth:[.06,0,0],t:.2}
  sample(idle);sample(moving,idle);sample(stop,moving)
  const {joints:q}=posture(moving)
  assert.equal(q.length,12)
  assert.equal(q[1],q[10]);assert.equal(q[4],q[7]);assert.notEqual(q[1],q[4])
  assert.deepEqual(posture(stop).joints,posture(idle).joints)
  const before=posture(moving)
  sample(moving,stop)
  assert.deepEqual(before,posture(moving))
})
test('lateral and rotational motion animate hips, lying down lowers body',()=>{
  for(const velocity of [[0,.6,0],[0,0,1.2]]){
    const s={truth:[0,0,0],t:1,velocity}
    sample(s)
    const {joints}=posture(s)
    assert.ok(joints.every(Number.isFinite))
    assert.ok(Math.abs(joints[0])>.01)
    const down={truth:s.truth,t:1.7,down:true}
    sample(down,s)
    assert.ok(posture(down).height<.15)
  }
})
