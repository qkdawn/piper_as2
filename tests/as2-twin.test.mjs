// Run with Node 24 after setting up the sensor dashboard's Three.js dependency.
import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync,existsSync} from 'node:fs'
import {registerHooks} from 'node:module'
import {gunzipSync} from 'node:zlib'

const three=new URL('../.cache/sensors/assets/node_modules/three/build/three.module.min.js',import.meta.url)
const asset=file=>new URL('../web/sensors/ui/as2/'+file,import.meta.url)
const {links}=JSON.parse(readFileSync(asset('rig.json')))
const data=gunzipSync(readFileSync(asset('model.bin.gz')))
const motorNames=['FR','FL','RR','RL'].flatMap(side=>['hip','thigh','calf'].map(j=>side+'_'+j))

test('mesh ranges and named motor mapping',()=>{
  assert.equal(Object.keys(links).length,17)
  let end=0
  for(const [name,p] of Object.entries(links)){
    assert.equal(p.offset,end)
    end+=p.vertices*12+p.indices*4
    assert.equal(p.indices%3,0)
    if(p.axis)assert.equal(name,motorNames[p.motor])
    const ix=new Uint32Array(data.buffer,data.byteOffset+end-p.indices*4,p.indices)
    assert.ok(ix.every(i=>i<p.vertices))
  }
  assert.equal(end,data.length)
})
async function loadView(module){
  const hook=registerHooks({resolve(name,ctx,next){
    return name==='./three.module.min.js'?{shortCircuit:true,url:three.href}:next(name,ctx)
  }})
  try{return await import('../web/sensors/ui/'+module)}
  finally{hook.deregister()}
}
test('joint isolation, base orientation, missing data and camera framing',{skip:!existsSync(three)},async()=>{
  const T=await import(three.href)
  const {assemble}=await loadView('twin.js')
  const rig=assemble(links,data.buffer.slice(data.byteOffset,data.byteOffset+data.length))
  assert.deepEqual(rig.drives.map(d=>d.node.name),motorNames)
  const angles=Array(4).fill([0,.75,-1.5]).flat(),q=[1,0,0,0]
  const feet=()=>rig.feet.map(f=>f.getWorldPosition(new T.Vector3()))
  rig.pose(q,angles)
  const reference=feet()
  const delta=new T.Vector3(.4,-.2,.65)
  rig.pose(q,angles,delta.toArray())
  feet().forEach((p,i)=>assert.ok(p.distanceTo(reference[i].clone().add(delta))<1e-6))
  rig.pose(q,angles)
  feet().forEach((p,i)=>assert.ok(p.distanceTo(reference[i])<1e-6))
  for(let i=0;i<12;i++){
    const changed=angles.slice()
    changed[i]+=.15
    rig.pose(q,changed)
    feet().forEach((foot,n)=>{
      const sameLeg=rig.feet[n].name.slice(0,2)===motorNames[i].slice(0,2)
      assert.equal(foot.distanceTo(reference[n])>.001,sameLeg)
    })
  }
  rig.pose([Math.SQRT1_2,0,0,Math.SQRT1_2],angles)
  feet().forEach((p,i)=>assert.ok(p.distanceTo(new T.Vector3(-reference[i].y,reference[i].x,reference[i].z))<1e-6))
  rig.pose(q,null)
  assert.ok(rig.feet.every(f=>!f.visible))
  rig.pose(null,null)
  assert.equal(rig.root.visible,false)
  const camera=new T.PerspectiveCamera(48,1,.02,240)
  camera.up.set(0,0,1)
  for(const a of [angles,[-.34,1.15,-2.65,.30,1.18,-2.70,-.29,1.25,-2.71,.29,1.21,-2.70]]){
    rig.pose(q,a)
    const focus=new T.Vector3(0,0,(Math.min(...feet().map(p=>p.z))+.098)/2)
    for(const aspect of [.74,1,1.48,2.1])for(const eye of [[1,0,.04],[0,-1,.04],[0,-.001,1],[.55,-.84,.35]]){
      const dir=new T.Vector3(...eye).normalize()
      camera.aspect=aspect;camera.updateProjectionMatrix()
      camera.position.copy(focus).add(dir);camera.lookAt(focus)
      camera.position.copy(focus).addScaledVector(dir,rig.fit(camera,focus,aspect))
      camera.updateMatrixWorld()
      rig.root.traverse(n=>{
        const box=n.geometry.boundingBox
        for(const x of [box.min.x,box.max.x])for(const y of [box.min.y,box.max.y])for(const z of [box.min.z,box.max.z]){
          const p=new T.Vector3(x,y,z).applyMatrix4(n.matrixWorld).project(camera)
          assert.ok(Math.abs(p.x)<.91&&Math.abs(p.y)<.91)
        }
      })
    }
  }
})

test('view drag ends on release or lost capture, preserving hover and wheel', {skip:!existsSync(three)}, async()=>{
  const {dragView}=await loadView('scene.js')
  const events=[], el={setPointerCapture:id=>events.push(id)}
  dragView(el,(x,y)=>events.push([x,y]),z=>events.push(z),()=>events.push('hover'))
  for(const end of [el.onpointerup,el.onlostpointercapture]){
    el.onpointerdown({pointerId:3,clientX:10,clientY:9})
    el.onpointermove({clientX:13,clientY:5})
    el.onpointermove({clientX:12,clientY:6})
    end()
    el.onpointermove({})
    el.onwheel({deltaY:-100,preventDefault:()=>events.push('wheel')})
    assert.deepEqual(events.splice(0),[3,[3,-4],[-1,1],'hover','wheel',-.1])
  }
})
