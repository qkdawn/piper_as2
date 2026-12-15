import test from 'node:test'
import assert from 'node:assert/strict'
import {displayTrack,projectTrack} from '../frontend/src/renderers/cloudTrack.js'
import {previewLayout} from '../frontend/src/renderers/previewView.js'

test('FAST-LIO markers share the nominal +Y up transformation of the preview',()=>{
  const track=[[.5,.75,-1],[1,1,2]]
  for(const step of [0,.06]){
    const frame=previewLayout(new Float32Array(track.flat()),step)
    assert.deepEqual(displayTrack(track,frame).flat(),[...frame.xyz])
  }
  for(const invalid of [undefined,[[0,1]],[[1,NaN,3]],[[1,2,3],null]]){
    assert.deepEqual(displayTrack(invalid,{step:.06}),[])
  }
})

test('the last position is projected with the same camera and is hidden behind it',()=>{
  const identity={elements:[1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]}
  const camera={matrixWorldInverse:identity,projectionMatrix:identity}
  assert.deepEqual(projectTrack([[0,0,0],[.5,.25,.2]],camera,800,600),
    {path:'M400 300L600 225',last:[600,225]})
  assert.deepEqual(projectTrack([[0,0,0],[0,0,2]],camera,800,600),{path:'M400 300',last:null})
})
