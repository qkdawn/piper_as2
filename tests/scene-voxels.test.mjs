import test from 'node:test'
import assert from 'node:assert/strict'
import {sceneCloud, cellSize} from '../frontend/src/renderers/sceneVoxels.js'

function frame(seq, ...xyz) {
  return {seq, data:Buffer.from(Float32Array.from(xyz).buffer).toString('base64')}
}
function check(actual, expected) {
  assert.equal(actual.length, expected.length)
  expected.forEach((v,i)=>assert.ok(Math.abs(actual[i]-v)<1e-7, `${actual[i]} != ${v}`))
}

test('saved PCD uses actual centroids, signed cells and lidar height without edits', () => {
  const cloud = Float32Array.of(-.001,0,-.341, .001,-.066,-.343, -.049,.03,-.322)
  const original = cloud.slice()
  check(sceneCloud()({cloud,lidarHeight:.342},true),[-.025,.015,.0105, .001,-.066,-.001])
  assert.deepEqual(cloud,original)
})

test('live and saved inputs agree and leave empty cells empty', () => {
  const points = [0,0,0, .002,.03,.01, 3*cellSize,0,0]
  const cloud = Float32Array.from(points)
  const saved = sceneCloud()({cloud,lidarHeight:0},true)
  check(saved,[.001,.015,.005,3*cellSize,0,0])
  assert.deepEqual(sceneCloud()({previewXYZ:frame(1,...points)},true),saved)
})

test('count individual hits across frames, deduplicate repaints and reset on toggle or restart', () => {
  const render = sceneCloud()
  const s = {run:'one',previewXYZ:frame(1,.01,0,0,.03,0,0)}
  check(render(s,true),[.02,0,0])
  assert.equal(render(s,true),undefined)
  s.previewXYZ=frame(2,.05,0,0)
  check(render(s,true),[.03,0,0])
  s.previewXYZ=frame(3,.05,0,0)
  check(render(s,true),[.035,0,0])
  check(render(s,false),[.05,0,0])
  check(render(s,true),[.05,0,0])
  check(render({...s,run:'two',previewXYZ:frame(3,.01,0,0)},true),[.01,0,0])
})

test('saved and live hits in a shared cell paint just one cube', () => {
  const render = sceneCloud()
  const cloud = Float32Array.of(.01,0,0,.03,0,0)
  check(render({cloud,lidarHeight:0,previewXYZ:frame(1,.05,0,0)},true),[.03,0,0])
  check(render({cloud,lidarHeight:0},true),[.02,0,0])
})
