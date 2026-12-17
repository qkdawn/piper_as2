import test from 'node:test'
import assert from 'node:assert/strict'
import {mapCenters, cellSize, cellCenter} from '../frontend/src/renderers/sceneVoxels.js'

test('saved returns align with live cells on both sides of zero without changing the PCD', () => {
  const points = Float32Array.of(-.001, 0, -.341, .001, -.066, -.343, -.049, .03, -.322)
  const original = points.slice()
  const centers = mapCenters(points,.342)
  assert.deepEqual(points, original)
  assert.deepEqual(centers, Float32Array.from([-1,0,0,0,-2,-1], cellCenter))
  assert.ok(Math.abs(centers[3]-centers[0]-cellSize)<1e-7)
})

test('empty cells remain unobserved and repeated observations occupy one cell', () => {
  const points = [0,0,0, .002,.03,.01, 3*cellSize,0,0]
  assert.deepEqual(mapCenters(points,0), Float32Array.from([0,0,0,3,0,0],cellCenter))
})