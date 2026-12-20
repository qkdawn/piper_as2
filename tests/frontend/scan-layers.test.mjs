import test from 'node:test'
import assert from 'node:assert/strict'
import {Scene} from 'three'
import {scanScene,scanXYZ} from '../../frontend/navigation/map/scanLayers.js'

test('decode signed centimetre differences and rotate body coordinates into Three.js',()=>{
 const bytes=Buffer.alloc(12)
 ;[300,-100,50,-400,200,-50].forEach((v,i)=>bytes.writeInt16LE(v,2*i))
 assert.deepEqual([...scanXYZ(bytes.toString('base64'))],[1,.5,-3,-1,0,1])
 assert.throws(()=>scanXYZ('AQ=='))
})

test('failed attempts and A* branches are separate from final tracking',()=>{
 const scene=new Scene(),trace=scanScene(scene)
 const path=Buffer.from([0,0,0,0,0,0,100,0,0,0,0,0]).toString('base64')
 assert.equal(trace.voxels('occupied',path),2)
 assert.equal(trace.voxels('inflated',path),2)
 assert.deepEqual(trace.attempts([{stages:{0:path,1:path,3:path,4:path}}]),
  {nodes:2,branches:1,candidates:1,rejected:1})
 assert.deepEqual(trace.attempts([]),{nodes:0,branches:0,candidates:0,rejected:0})
 trace.dispose()
 assert.ok(scene.children.every(group=>!group.children.length))
})
