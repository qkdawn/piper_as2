import * as T from 'three'
import {posture} from './gait.js'
import {stage,groundGrid,orbit,trajectory,vertices} from './scene.js'
import {loadRig} from './twin.js'

export async function world(signal,ui,host,viewport){
  signal.throwIfAborted()
  const rig = await loadRig()
  signal.throwIfAborted()
  const {canvas,scene,camera,onResize,dispose:release,draw:render}=stage(host,{fov:41,near:.025,far:80,pixels:1.4,bg:0xdce7f2})
  canvas.id='three'
  const sun=new T.DirectionalLight(0xfff9ee,2.35)
  sun.position.set(3,-5,8);scene.add(sun,new T.HemisphereLight(0xfafcff,0xaabdd2,1.9))
  groundGrid(scene,32,64,0x9fb4cb,0xbcd0df)
  const sole=-rig.feet[0].geometry.boundingBox.min.z
  let pose,animation,queued,next
  scene.add(rig.root)
  const shade=new T.Mesh(new T.CircleGeometry(.44,48),new T.MeshBasicMaterial({color:0x344a62,transparent:true,opacity:.17}))
  shade.scale.y=.54;scene.add(shade)
  const crate=new T.Mesh(new T.BoxGeometry(.68,.68,1),new T.MeshStandardMaterial({color:0xe7803b}))
  scene.add(crate)
  const signals=new T.Points(new T.BufferGeometry(),new T.PointsMaterial({color:0x00a993,size:.04}))
  const route=trajectory(scene,0x125ee4,.032),history=trajectory(scene,0x078ca5,.035)
  const goal=new T.Mesh(new T.RingGeometry(.14,.22,36),new T.MeshBasicMaterial({color:0xf18a18,side:T.DoubleSide}))
  scene.add(signals,goal)
  const controls=orbit(canvas,draw,{home:[-2.38,.59,1],tilt:[.14,1.35],range:[.38,2],vertical:.008})
  let walls=false,state
  function add(x,y,u,v){
    const geo=new T.BoxGeometry(u-x,v-y,1.1)
    const mesh=new T.Mesh(geo,new T.MeshStandardMaterial({color:0x839bb6,transparent:true,opacity:.54,depthWrite:false}))
    mesh.position.set((x+u)/2,(y+v)/2,.55)
    mesh.add(new T.LineSegments(new T.EdgesGeometry(geo),new T.LineBasicMaterial({color:0x758ca8,transparent:true,opacity:.7})))
    scene.add(mesh)
  }
  function draw(){
    if(state?.truth&&pose)render(positionCamera)
  }
  function positionCamera(){
    const [x,y,a]=pose.truth
    const r=controls.radius*2.05*Math.max(1,.71/camera.aspect)
    rig.root.visible=shade.visible=ui.lens!=='first'
    if(ui.lens==='first'){
      camera.position.set(x,y,pose.height+.13)
      camera.lookAt(x+Math.cos(a),y+Math.sin(a),pose.height+.05)
    }else{
      if(ui.lens==='top')camera.position.set(x,y-.001,r*2)
      else camera.position.set(x,y,0).add(controls.offset(r,ui.lens==='follow'?a:0))
      camera.lookAt(x,y,.24)
    }
  }
  // Coalesce telemetry while the previous WebGL frame is still being painted.
  function update(s,t,snap=false){
    next={s,t,snap}
    if(queued)return
    queued=requestAnimationFrame(now=>{
      queued=null
      present(next.s,next.t,next.snap,now)
    })
  }
  function present(s,target,snap,start){
    const prev=state
    state=s
    cancelAnimationFrame(animation)
    const physical=s?.angles?.length===12&&s.position_m&&s.quaternion_wxyz
    if(!physical&&!s?.motion)return
    const dt=s.t-prev?.t
    const duration=!physical&&!snap&&canvas.parentElement.id==='view'&&prev?.motion&&dt>0&&dt<.6?Math.min(210,1000*dt):0
    function frame(now){
      const f=duration?Math.min(1,Math.max(0,(now-start)/duration)):1
      pose=physical?{truth:s.truth,height:s.position_m[2]}:posture(s,duration?prev:s,f)
      const [x,y,a]=pose.truth
      if(physical)rig.pose(s.quaternion_wxyz,s.angles,s.position_m)
      else rig.pose([Math.cos(a/2),0,0,Math.sin(a/2)],pose.joints,[x,y,pose.height+sole])
      shade.position.set(x,y,.009);shade.rotation.z=a
      draw()
      if(f<1)animation=requestAnimationFrame(frame)
    }
    if(!walls&&s.walls){s.walls.forEach(b=>add(...b));walls=true}
    const [x,y,a]=s.truth

    crate.visible=!!s.crate
    if(s.crate)crate.position.set(...s.crate,.5)
    goal.visible=!!target
    if(target)goal.position.set(target[0],target[1],.025)
    route(s.path)
    history(s.trail)
    const scan=s.scan||[]
    const {position}=vertices(signals,scan.length)
    scan.forEach((r,i)=>{
      const d=a-Math.PI+2*Math.PI*i/scan.length
      position.setXYZ(i,x+Math.cos(d)*r,y+Math.sin(d)*r,.36)
    })
    frame(start)
  }
  canvas.ondblclick=()=>controls.reset()
  onResize(draw,viewport)
  function dispose(){
    cancelAnimationFrame(animation)
    cancelAnimationFrame(queued)
    release()
  }
  return {draw, update, canvas, dispose, toggle(){controls.radius=1;draw()}}
}
