import test from 'node:test'
import assert from 'node:assert/strict'
import {Scene} from 'three'
import {scanScene,scanXYZ} from '../../frontend/navigation/map/scanLayers.js'

test('SCAN marker is asymmetric about query height and contact comes from the probe',()=>{
 const scene=new Scene(),trace=scanScene(scene)
 trace.cylinders({radius:.39044,up:.1,down:.4,probes:[[.2425,0,.4],[-.2425,0,.4]],hits:[1,0]})
 const group=scene.children.find(g=>g.children.length)
 const [front,,point,rear]=group.children
 assert.equal(front.position.z,-.2425)
 assert.equal(rear.position.z,.2425)
 assert.equal(front.position.y,.25)
 assert.equal(front.geometry.parameters.height,.5)
 assert.equal(point.position.y,.4)
 assert.notEqual(front.material.color.getHex(),rear.material.color.getHex())
 trace.toggle('cylinders',false)
 assert.equal(group.visible,false)
 trace.cylinders(null)
 assert.equal(group.children.length,0)
})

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
