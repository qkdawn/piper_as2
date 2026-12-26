import test from 'node:test'
import assert from 'node:assert/strict'
import {viewGesture,encodeCloud,decodeCloud,localMap,jointSample,driveJoints,rigFeedback,previewMotion,proximity} from '../../frontend/quest/cloud.js'
import {chaseView,followPose,nearField} from '../../frontend/quest/chase.js'
import {attachCloud} from '../../frontend/control/input/vrCloud.js'

const pose=[0,0,0,0]
const point=Buffer.from(new Int16Array([2000,100,500,1]).buffer).toString('base64')
const packet=(echo,time=1,p=pose,frame)=>encodeCloud(point,p,time,echo,frame)

for (const layout of ['single','dual']) test(layout+' short click, hold, repeat and tracking loss',()=>{
  const read=viewGesture()
  const step=(now,pressed,extra)=>read({layout,visible:true,tracked:true,centered:true,pressed,...extra},now)
  assert.equal(step(0,true),undefined)
  assert.equal(step(1000,false),undefined)
  step(1020,true)
  assert.equal(step(1180,false),'guide')
  step(1200,true)
  assert.equal(step(1849,true),undefined)
  assert.equal(step(1850,true),'view')
  assert.equal(step(2600,true),undefined)
  assert.equal(step(2700,false),undefined)
  for (const interrupted of [{tracked:false},{visible:false},{centered:false},{layout:'other'}]) {
    step(3000,true)
    step(3300,true,interrupted)
    assert.equal(step(3800,true),undefined)
    assert.equal(step(4000,false),undefined)
  }
  step(4100,true)
  assert.equal(step(4750,false),'view')
})

test('a fixed map keeps rear observations, known colours, and the moving footprint',()=>{
  const map=localMap(), xyz=new Float32Array(18), rgb=new Uint8Array(18)
  const frame=new Uint8ClampedArray(320*180*4)
  const first=decodeCloud(packet(10,1,pose,frame),10)
  assert.ok(map.put(first))
  assert.deepEqual(map.fill(xyz,rgb),{n:1,colored:1})
  assert.deepEqual([...rgb.slice(0,3)],[0,0,0])
  assert.equal(map.put(first),false)
  assert.equal(map.put(decodeCloud(packet(20,.9),21)),false)
  for (let i=1;i<=12;i++) {
    const t=10+i*500
    map.put(decodeCloud(packet(t,1+i*.5),t))
  }
  assert.deepEqual(map.fill(xyz,rgb),{n:1,colored:1})
  assert.ok(map.put(decodeCloud(packet(6300,7.3,[.5,0,0,Math.PI/2]),6302)))
  assert.deepEqual(map.fill(xyz,rgb),{n:2,colored:1})
  assert.deepEqual(map.pose,[.5,0,0,Math.PI/2])
  assert.ok(Math.abs(map.center[0]-.18)<.001)
  assert.equal(map.path.length,2)
  assert.equal(xyz[0],2)
  assert.ok(Math.abs(xyz[3]-.4)<1e-5 && Math.abs(xyz[4]-2)<1e-5)
  assert.ok(map.put(decodeCloud(packet(6800,7.8,[.5,0,0,Math.PI]),6802)))
  assert.equal(map.fill(xyz,rgb).n,3)
  assert.ok(xyz[0]>map.pose[0] && xyz[6]<map.pose[0])
  assert.equal(decodeCloud(packet(1),900),undefined)
  assert.equal(decodeCloud(packet(10),9),undefined)
  assert.equal(decodeCloud(new ArrayBuffer(65),1),undefined)
  assert.equal(encodeCloud(point,null,1,1),undefined)
  map.put(decodeCloud(packet(7000,8,[4,0,0,0]),7000))
  assert.equal(map.fill(xyz,rgb).n,1)
  assert.equal(map.path.length,1)
})

test('map starts at the first odometry heading, pans after the margin, and expires unobserved voxels',()=>{
  const map=localMap()
  for(let i=0;i<=100;i++){
    const time=i*1000+1
    map.put(decodeCloud(packet(time,i+1,[10,8+i*.1,.4,Math.PI/2]),time))
  }
  assert.ok(Math.abs(map.pose[0]-10)<.001 && Math.abs(map.pose[1])<.001)
  assert.ok(Math.abs(map.center[0]-9.68)<.001)
  assert.equal(map.count,90)
  map.clear()
  assert.equal(map.count,0)
  assert.equal(map.pose,undefined)
})

test('near field follows the robot at a low angle and clips display only, including after turns',()=>{
  const map=localMap()
  const step=(t,pose)=>assert.ok(map.put(decodeCloud(packet(t,t,pose),t)))
  step(1,[0,0,0,0])
  const xyz=new Float32Array(9)
  const first=nearField(map)
  assert.ok(first.eye[2]>1 && first.eye[2]<1.8)
  assert.ok(first.eye[0]<-1 && first.eye[1]<0 && first.target[0]>0)
  assert.equal(first.visible(3.6,0,.5),false)
  assert.equal(first.visible(1,2.2,.4),false)
  assert.equal(first.visible(-1,-.7,.9),false)
  assert.equal(first.visible(-1,-.7,.02),true)
  assert.equal(first.visible(-.4,-.3,.8),true)
  assert.equal(map.fill(xyz,null,first.visible).n,1)
  step(2,[0,0,0,Math.PI])
  const reverse=nearField(map)
  assert.ok(reverse.eye[0]>1 && reverse.eye[1]>0 && reverse.target[0]<0)
  assert.equal(map.fill(xyz,null,reverse.visible).n,1)
  assert.equal(map.count,2)
  assert.equal(map.fill(xyz,new Uint8Array(9)).n,2)
  step(3,[.4,.2,.1,Math.PI/2])
  const turn=nearField(map)
  assert.ok(turn.eye[1]<-.9 && turn.eye[0]>1 && turn.target[1]>.2)
  assert.equal(turn.visible(.4,3.6,.6),true)
  assert.equal(turn.visible(.4,3.9,.6),false)
})

test('oblique camera follows behind the robot through a turn and looks ahead of it',()=>{
  for(const a of [0,Math.PI/2,-Math.PI/2,Math.PI]) {
    const {eye,target}=followPose({pose:[5,-8,1,a],center:[5,-8]})
    const along=([x,y])=>(x-5)*Math.cos(a)+(y+8)*Math.sin(a)
    assert.ok(along(eye)<-2 && eye[2]>3)
    assert.ok(along(target)>.4 && target[2]<1.3)
  }
})

test('Quest can use in-tab motor frames without a poll and respects SDK suspension and expiry',()=>{
  const q=Array(12).fill(.25)
  const frame={time:900,q}
  assert.deepEqual(driveJoints(null,0,frame,1000).joints,{q,age:100})
  assert.equal(driveJoints({paused:true},0,frame,1000).joints,null)
  assert.equal(driveJoints(null,0,frame,3900).joints,null)
  const low={fresh:true,age_ms:750,joints_rad:q}
  assert.equal(driveJoints(low,110,{...frame,q:[1,2]},1000).joints.age,860)
  assert.equal(driveJoints(low,110,frame,1000).joints.age,100)
  assert.equal(rigFeedback({legacy:true}).notice,'请刷新电脑驾驶页')
})

test('live rig accepts only twelve fresh joint angles and does not synthesize missing posture',()=>{
  const q=Array(4).fill([0,.71,-1.56]).flat()
  const low={joints_rad:q,fresh:true,age_ms:200}
  const joints=jointSample(low,150)
  assert.deepEqual(joints,{q,age:350})
  assert.equal(jointSample({...low,paused:true},10),null)
  assert.equal(jointSample({...low,joints_rad:q.slice(1)},10),null)
  assert.equal(jointSample(low,2800),null)
  const info={connected:true,age_ms:80,rpy_deg:[10,-15,167],joints}
  assert.deepEqual(rigFeedback(info).q,q)
  assert.ok(Math.abs(rigFeedback(info).rpy[0]-Math.PI/18)<1e-6)
  assert.ok(Math.abs(rigFeedback(info).rpy[2]-167*Math.PI/180)<1e-6)
  assert.equal(rigFeedback({...info,age_ms:900}).rpy,null)
  assert.equal(rigFeedback({...info,joints:{q,age:3010}}).q,null)
  assert.equal(rigFeedback({...info,connected:false}).q,null)
})

function observed(rows,lag=0,frame=new Uint8ClampedArray(320*180*4)) {
  const bytes=Buffer.from(new Int16Array(rows.flat()).buffer).toString('base64')
  return decodeCloud(encodeCloud(bytes,pose,1,100,frame,lag),110)
}

test('latest returns measure from the body shell and keep the exact nearest video pixel',()=>{
  const scan=observed([[680,0,40,1],[300,0,430,5],[820,0,1350,5],[1825,0,420,81],
    [1125,0,310,57301],[0,500,600,-1],[0,-1350,310,-1],[-625,0,220,-1]])
  const {hits,nearest,conflict}=proximity(scan,null,220)
  assert.equal(hits.length,5)
  assert.ok(Math.abs(nearest.front.d-.6)<1e-5)
  assert.equal(nearest.front.pixel,57301)
  assert.deepEqual(['front','left','right','rear'].map(k=>nearest[k].level),[2,3,1,3])
  assert.equal(conflict,false)
  assert.equal(nearest.rear.pixel,undefined)
  const hidden=observed([[720,0,420,-1],[915,0,330,131]])
  assert.equal(proximity(hidden,null,115).nearest.front.pixel,undefined)
  assert.deepEqual(proximity(observed([[540,0,0,2]]),null,110).nearest,{})
})

test('sweeps follow accepted jog speed and direction, including reverse and rotating tips',()=>{
  const jog={vr:true,command:'forward+turn-left',speeds:[.48,.1,.85]}
  const left=previewMotion(jog)
  assert.deepEqual(left,[.48,.85])
  for(const extra of [{vr:false},{stopping:true},{command:'stop'},{speeds:null}])
    assert.equal(previewMotion({...jog,...extra}),null)
  const turn=observed([[630,540,440,1]])
  assert.equal(proximity(turn,left,110).conflict,true)
  assert.equal(proximity(turn,[.48,-.85],110).conflict,false)
  assert.equal(proximity(turn,[.48,0],110).conflict,false)
  const rear=observed([[-980,0,290,-1]])
  assert.equal(proximity(rear,[-.48,0],110).conflict,true)
  assert.equal(proximity(rear,[-.12,0],110).conflict,false)
  assert.equal(proximity(observed([[270,385,420,-1]]),[0,.85],110).conflict,true)
})

test('no proximity indication from expired or old-format packets, even with a dense map',()=>{
  const scan=observed([[580,0,400,9]],300)
  assert.ok(proximity(scan,[.12,0],799).conflict)
  assert.equal(proximity(scan,[.12,0],800),null)
  scan.data.setUint16(48,0,true)
  assert.equal(proximity(decodeCloud(scan.data.buffer,101),null,102),null)
})

test('a short outage hides the stale scan and resumes with the same map on a fresh echo',async t=>{
  let now=100
  t.mock.method(performance,'now',()=>now)
  const sent=[], channel={readyState:'open',send:v=>sent.push(v)}
  const view=chaseView(async()=>()=>({canvas:'render',colored:1}))
  view.attach(channel)
  view.toggle(false)
  assert.equal(sent.length,0)
  view.toggle(true)
  await Promise.resolve()
  assert.ok(view.requested)
  assert.equal(view.canvas,undefined)
  channel.onmessage({data:packet(90)})
  assert.equal(view.canvas,undefined)
  channel.onmessage({data:packet(100)})
  assert.equal(view.canvas,'render')
  assert.ok(view.risk.nearest.front)
  assert.ok(view.nearby)
  assert.match(view.label,/航向 0°/)
  view.toggleMap()
  assert.match(view.label,/RGB/)
  view.toggleMap()
  assert.match(view.label,/航向 0°/)
  assert.equal(view.map.count,1)
  now=245
  view.update({connected:true,age_ms:22,motion:[.12,0]})
  now=300
  view.tick(true)
  assert.deepEqual(sent,['100','300'])
  now=1100
  view.update({connected:true,age_ms:22})
  assert.equal(view.risk,null)
  assert.equal(view.canvas,'render')
  now=1650
  view.tick(true)
  assert.equal(sent.at(-1),'1650')
  assert.ok(view.requested && view.recovering)
  assert.match(view.label,/自动重连/)
  assert.equal(view.canvas,undefined)
  assert.equal(view.risk,undefined)
  assert.equal(view.map.count,1)
  channel.onmessage({data:packet(1649,2)})
  channel.onmessage({data:packet(1650,1)})
  assert.equal(view.canvas,undefined)
  channel.onmessage({data:packet(1650,2,[.5,0,0,0])})
  assert.equal(view.canvas,'render')
  assert.equal(view.recovering,false)
  assert.equal(view.map.count,2)
  assert.equal(view.map.pose[0],.5)
  assert.ok(view.risk.nearest.front)
})

test('silent reader gets one restart, then only new requests in the new map are valid',async t=>{
  let now=100
  t.mock.method(performance,'now',()=>now)
  const sent=[], channel={readyState:'open',send:v=>sent.push(v)}
  const view=chaseView(async()=>()=>({canvas:'render'}))
  view.attach(channel)
  view.toggle(true)
  await Promise.resolve()
  channel.onmessage({data:packet(100,50)})
  now=1700
  view.tick(true)
  now=3100
  view.tick(true)
  assert.deepEqual(sent,['100','1700','off'])
  assert.equal(view.map.count,0)
  now=4300
  view.tick(true)
  assert.equal(sent.at(-1),'off')
  now=4500
  view.tick(true)
  channel.onmessage({data:packet(4400,52)})
  assert.equal(view.canvas,undefined)
  assert.equal(sent.at(-1),'4500')
  channel.onmessage({data:packet(4500,1)})
  assert.equal(view.canvas,'render')
  assert.equal(view.recovering,false)
})

test('reader errors back off without extending the deadline, including on initial connection',async t=>{
  let now=100
  t.mock.method(performance,'now',()=>now)
  const sent=[], channel={readyState:'open',send:v=>sent.push(v)}
  const view=chaseView(async()=>()=>({canvas:'render'}))
  view.attach(channel)
  view.toggle(true)
  await Promise.resolve()
  for (const delay of [1000,2000,4000,4000]) {
    channel.onmessage({data:'unavailable'})
    assert.ok(view.recovering)
    const n=sent.length
    now+=delay-1
    view.tick(true)
    channel.onmessage({data:'unavailable'})
    assert.equal(sent.length,n)
    now++
    view.tick(true)
    assert.equal(sent.at(-1),String(now))
  }
  channel.onmessage({data:'unavailable'})
  now=14101
  view.tick(true)
  assert.equal(sent.at(-1),'off')
  assert.equal(view.requested,false)
  assert.equal(view.recovering,false)
  channel.onmessage({data:packet(now)})
  assert.equal(view.canvas,undefined)
})

test('cancel, video loss, disconnect or a channel change ends recovery even with late packets',async t=>{
  let now=100
  t.mock.method(performance,'now',()=>now)
  for(const end of [v=>v.toggle(true),v=>v.tick(false),v=>v.update({connected:false}),v=>v.attach(null),v=>v.cancel()]){
    const sent=[], channel={readyState:'open',send:v=>sent.push(v)}
    const view=chaseView(async()=>()=>({canvas:'render'}))
    view.attach(channel)
    view.toggle(true)
    await Promise.resolve()
    channel.onmessage({data:packet(now)})
    channel.onmessage({data:'unavailable'})
    assert.ok(view.recovering)
    assert.equal(view.canvas,undefined)
    assert.equal(view.risk,undefined)
    end(view)
    assert.equal(sent.at(-1),'off')
    const n=sent.length
    now+=2500
    view.tick(true)
    channel.onmessage?.({data:packet(now,2)})
    assert.equal(view.requested,false)
    assert.equal(view.canvas,undefined)
    assert.equal(sent.length,n)
    view.attach(null)
    assert.equal(channel.onmessage,null)
  }
})

test('desktop starts on demand, avoids congestion and reopens the preview for the headset',async t=>{
  const sends=[], channel={readyState:'open',send:v=>sends.push(v)}
  const pc={createDataChannel(label,options){
    assert.equal(label,'as2-cloud-v1')
    assert.equal(options.maxRetransmits,0)
    return channel
  }}
  let ws, closed=0, busy=true, now=10, callback
  const video={play:async()=>{},requestVideoFrameCallback:fn=>{callback=fn},videoWidth:1280,videoHeight:720}
  const pixels=new Uint8ClampedArray(320*180*4)
  pixels.set([8,120,250],4)
  const context={drawImage(){},getImageData(){return {data:pixels}}}
  const stream={}
  t.mock.method(performance,'now',()=>now)
  const globals={
    document:{createElement:tag=>tag==='video'?video:{getContext:()=>context}},
    location:new URL('http://127.0.0.1:8765/real'),
    WebSocket:class {
      constructor(url){assert.equal(url.href,'ws://127.0.0.1:8765/api/vr/cloud');ws=this}
      send(s){assert.equal(s,'next')}
      close(){closed++}
    },
  }
  for (const [key,value] of Object.entries(globals)){
    const old=Object.getOwnPropertyDescriptor(globalThis,key)
    Object.defineProperty(globalThis,key,{value,configurable:true})
    t.after(()=>old?Object.defineProperty(globalThis,key,old):delete globalThis[key])
  }
  const cleanup=attachCloud(pc,()=>stream,()=>busy)
  t.after(cleanup)
  assert.equal(ws,undefined)
  channel.onmessage({data:'10'})
  ws.onopen()
  const data=JSON.stringify({calibrated:true,projected:point,pose,stamp:'1000000000'})
  ws.onmessage({data})
  assert.equal(sends.length,0)
  now=310
  callback(260)
  busy=false
  ws.onmessage({data})
  assert.equal(sends.length,1)
  const history=localMap(), rgb=new Uint8Array(3)
  history.put(decodeCloud(sends[0],20))
  assert.equal(history.fill(new Float32Array(3),rgb).colored,1)
  assert.deepEqual([...rgb],[8,120,250])
  channel.onmessage({data:'off'})
  assert.equal(closed,1)
  assert.equal(video.srcObject,null)

  const view=chaseView(async()=>()=>({canvas:'render'}))
  const headset={readyState:'open',send:data=>channel.onmessage({data})}
  channel.send=data=>headset.onmessage({data})
  view.attach(headset)
  view.toggle(true)
  await Promise.resolve()
  ws.onopen()
  ws.onmessage({data})
  assert.equal(view.canvas,'render')
  const original=ws
  now+=2000
  view.tick(true)
  assert.equal(ws,original)
  assert.ok(view.recovering)
  now+=1100
  view.tick(true)
  assert.equal(closed,2)
  now+=1500
  view.tick(true)
  assert.notEqual(ws,original)
  ws.onopen()
  ws.onmessage({data})
  assert.equal(view.canvas,'render')
  ws.onclose()
  assert.ok(view.recovering)
  now+=1000
  view.tick(true)
  ws.onopen()
  ws.onmessage({data})
  assert.equal(view.canvas,'render')
  view.cancel()
  assert.equal(video.srcObject,null)
})
