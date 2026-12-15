import test from 'node:test'
import assert from 'node:assert/strict'
import {previewLayout,exteriorView,interiorView,eyeBlocked} from '../frontend/src/renderers/previewView.js'

// AS2 camera_init, +Y up. A long room with an obstacle at the old fixed eye.
function room({roof=true,extra=[]}={}){
  const xyz=[]
  for(let x=-32;x<=32;x++)for(let z=-16;z<=16;z++){
    xyz.push(x/10,-.4,z/10)
    if(roof)xyz.push(x/10,2.6,z/10)
    if(Math.abs(x)===32||Math.abs(z)===16){
      for(let y=-3;y<26;y++)xyz.push(x/10,y/10,z/10)
    }
  }
  for(let y=-3;y<16;y++)for(let z=6;z<11;z++)xyz.push(0,y/10,z/10)
  return Float32Array.from([...xyz,...extra])
}

test('frame and slice the room without cropping or rewriting the source map',()=>{
  const data=room({extra:[0,2,55]}),original=data.slice()
  const layout=previewLayout(data,.1)
  assert.deepEqual(data,original)
  assert.equal(layout.xyz.length,data.length)
  assert.deepEqual([...layout.xyz.slice(-3)],[0,-55,2])
  assert.ok(layout.cut>1&&layout.cut<2)
  const full=exteriorView(layout,null,1),open=exteriorView(layout,layout.cut,1)
  assert.ok(Math.abs(open.focus[1])<.1)
  assert.ok(open.orbit[2]<15)
  assert.ok(open.focus[2]<full.focus[2])
  assert.ok(open.orbit[1]>full.orbit[1])
  assert.ok(exteriorView(layout,layout.cut,.6).orbit[2]>open.orbit[2])
})

test('enter clear floor space facing into the room and detect a newly obstructed eye',()=>{
  const layout=previewLayout(room(),.1)
  assert.equal(eyeBlocked(layout,[0,-.85,0]),true)
  const {position,heading}=interiorView(layout)
  assert.equal(eyeBlocked(layout,position),false)
  const [x,y,z]=position
  assert.ok(z>layout.floor+1&&z<2)
  for(let d=.1;d<2;d+=.1){
    assert.equal(eyeBlocked(layout,[x+Math.cos(heading)*d,y+Math.sin(heading)*d,z]),false)
  }
  const next=previewLayout(room({extra:[x,z,-y]}),.1)
  assert.equal(eyeBlocked(next,position),true)
  const moved=interiorView(next)
  assert.equal(eyeBlocked(next,moved.position),false)
})

test('open walls, thin scans and legacy point data do not trigger a false roof',()=>{
  assert.equal(previewLayout(room({roof:false,extra:[0,8,0]}),.1).cut,null)
  const wall=[]
  for(let i=0;i<30;i++)for(let j=0;j<25;j++)wall.push(i/10,j/10,0)
  for(const data of [Float32Array.from(wall),Float32Array.of(1,2,3)]){
    const layout=previewLayout(data,.06)
    assert.equal(layout.cut,null)
    assert.equal(interiorView(layout),null)
  }
  const raw=room(),legacy=previewLayout(raw,0)
  assert.equal(legacy.xyz,raw)
  assert.equal(legacy.cut,null)
  assert.equal(interiorView(legacy),null)
  // A camera_init cloud can also be drawn as points, without a cell size.
  const cameraInit=previewLayout(raw,0,true)
  assert.ok(cameraInit.cut>1)
  assert.ok(interiorView(cameraInit))
})
