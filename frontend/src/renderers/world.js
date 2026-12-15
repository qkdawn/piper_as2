import * as T from 'three'
import {posture} from './gait.js'
import {stage,groundGrid,orbit,vertices} from './scene.js'
import {attitude,loadTerrain} from './terrain.js'
import {arena,laserHit} from '../services/scenes.js'
import {loadRig} from './twin.js'

export async function world(signal,ui,host,viewport){
  signal.throwIfAborted()
  const rig = await loadRig()
  signal.throwIfAborted()
  const {canvas,scene,renderer,camera,onResize,dispose:release,draw:render}=stage(host,{fov:41,near:.025,far:80,pixels:1.4,bg:0xdce7f2})
  canvas.id='three'
  const sun=new T.DirectionalLight(0xfff9ee,2.35)
  sun.position.set(3,-5,8);scene.add(sun,new T.HemisphereLight(0xfafcff,0xaabdd2,1.9))
  const room=new T.Group()
  scene.add(room)
  groundGrid(room,32,64,0x9fb4cb,0xbcd0df)
  const sole=-rig.feet[0].geometry.boundingBox.min.z
  let pose,animation,queued,next
  scene.add(rig.root)
  const shade=new T.Mesh(new T.CircleGeometry(.44,48),new T.MeshBasicMaterial({color:0x344a62,transparent:true,opacity:.17}))
  shade.scale.y=.54;scene.add(shade)
  const crate=new T.Mesh(new T.BoxGeometry(.68,.68,1),new T.MeshStandardMaterial({color:0xe7803b}))
  scene.add(crate)
  const signals=new T.Points(new T.BufferGeometry(),new T.PointsMaterial({color:0x00a993,size:.04}))
  const route=trajectory(0x125ee4,.045),history=trajectory(0x078ca5,.048)
  const goal=new T.Mesh(new T.RingGeometry(.14,.22,36),new T.MeshBasicMaterial({color:0xf18a18,side:T.DoubleSide}))
  scene.add(signals,goal)
  const home=[-2.38,.59,1],mineHome=[-2.99,.43,1]
  const controls=orbit(canvas,draw,{home,tilt:[.14,1.35],range:[.38,2],vertical:.008})
  let walls=false,state,spec,terrain,pending
  function add(x,y,u,v){
    const geo=new T.BoxGeometry(u-x,v-y,1.1)
    const mesh=new T.Mesh(geo,new T.MeshStandardMaterial({color:0x839bb6,transparent:true,opacity:.54,depthWrite:false}))
    mesh.position.set((x+u)/2,(y+v)/2,.55)
    mesh.add(new T.LineSegments(new T.EdgesGeometry(geo),new T.LineBasicMaterial({color:0x758ca8,transparent:true,opacity:.7})))
    room.add(mesh)
  }
  const floor=(x,y)=>terrain?terrain.floor(x,y):0
  function trajectory(color,dz){
    const line=new T.LineSegments(new T.BufferGeometry(),new T.LineBasicMaterial({color}))
    scene.add(line)
    return (points=[])=>{
      const {position}=vertices(line,Math.max(0,points.length-1)*2)
      let count=0,previous
      for(const [x,y] of points){
        const z=floor(x,y)
        if(z==null){previous=null;continue}
        if(previous){
          position.setXYZ(count++,...previous)
          position.setXYZ(count++,x,y,z+dz)
        }
        previous=[x,y,z+dz]
      }
      line.geometry.setDrawRange(0,count)
    }
  }
  async function switchScene(item){
    spec=item
    pending?.abort()
    terrain?.dispose()
    terrain=null
    ui.sceneError=false
    ui.sceneNotice=''
    ui.floor=ui.heights=null
    room.visible=item.id===arena.id
    renderer.localClippingEnabled=!room.visible
    scene.background=room.visible?null:new T.Color(0x263445)
    scene.fog=room.visible?null:new T.Fog(0x263445,8,32)
    camera.fov=room.visible?41:55
    camera.far=room.visible?80:32
    pose=null
    controls.reset(room.visible?home:mineHome)
    renderer.clear()
    delete canvas.dataset.scene
    if(room.visible){canvas.dataset.scene=arena.id;return}
    if(item.missing){
      ui.sceneNotice='对应版本的三维场景未安装'
      ui.sceneError=true
      return
    }
    ui.sceneNotice='正在加载三维场景…'
    const request=pending=new AbortController()
    try{
      const loaded=await loadTerrain(item,AbortSignal.any([signal,request.signal,AbortSignal.timeout(60000)]))
      if(signal.aborted||request.signal.aborted)return loaded.dispose()
      terrain=loaded
      scene.add(terrain.root)
      ui.floor=terrain.floor
      ui.heights=terrain.heights
      ui.sceneNotice=''
      if(next)update(next.s,next.t,true)
    }catch{
      if(request.signal.aborted||signal.aborted)return
      ui.sceneError=true
      ui.sceneNotice='三维场景加载失败'
    }
  }
  function draw(){
    if(state?.truth&&pose)render(positionCamera)
  }
  function positionCamera(){
    const [x,y,a]=pose.truth,z=pose.ground
    const r=controls.radius*2.05*Math.max(1,.71/camera.aspect)
    rig.root.visible=shade.visible=ui.lens!=='first'
    if(ui.lens==='first'){
      const dx=Math.cos(a),dy=Math.sin(a)
      camera.position.set(x,y,z+pose.height+.13)
      camera.lookAt(x+dx,y+dy,z+pose.height+.05+dx*pose.dx+dy*pose.dy)
    }else{
      if(ui.lens==='top')camera.position.set(x,y-.001,z+r*2)
      else camera.position.set(x,y,z).add(controls.offset(r,ui.lens==='follow'?a:0))
      const follow=terrain&&ui.lens==='follow'
      camera.lookAt(x,y,z+(follow?.24+Math.min(.48,.22*r):.24))
    }
    terrain?.frame(camera,pose,ui.lens)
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
    const item=ui.scene||arena
    const prev=item===spec?state:null
    if(item!==spec)switchScene(item)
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
      pose.ground=s.ground??floor(x,y)??0
      if(duration&&Number.isFinite(prev.ground))pose.ground=prev.ground+(pose.ground-prev.ground)*f
      const [dx,dy]=s.slope||[0,0]
      pose.dx=dx
      pose.dy=dy
      const q=attitude(a,dx,dy)
      if(physical)rig.pose(s.quaternion_wxyz,s.angles,s.position_m)
      else rig.pose([q.w,q.x,q.y,q.z],pose.joints,[x,y,pose.ground+(pose.height+sole)*Math.hypot(dx,dy,1)])
      shade.position.set(x,y,pose.ground+.014)
      shade.quaternion.copy(q)
      draw()
      if(terrain&&canvas.dataset.scene!==item.id)canvas.dataset.scene=item.id
      if(f<1)animation=requestAnimationFrame(frame)
    }
    if(!walls&&room.visible&&s.walls?.length){s.walls.forEach(b=>add(...b));walls=true}
    const [x,y,a]=s.truth

    crate.visible=!!s.crate
    if(s.crate)crate.position.set(...s.crate,(floor(...s.crate)??0)+.5)
    const goalZ=target?floor(...target):null
    goal.visible=goalZ!=null
    if(goal.visible)goal.position.set(target[0],target[1],goalZ+.045)
    route(s.path)
    history(ui.options?.showTrail===false?[]:s.trail)
    const scan=ui.options?.showLaser===false?[]:s.scan||[]
    const {position}=vertices(signals,scan.length)
    let hits=0
    scan.forEach((r,i)=>{
      if(!laserHit(r))return
      const d=a-Math.PI+2*Math.PI*i/scan.length
      const u=x+Math.cos(d)*r,v=y+Math.sin(d)*r
      const z=floor(u,v)??floor(u-.1*Math.cos(d),v-.1*Math.sin(d))??s.ground??0
      position.setXYZ(hits++,u,v,z+(s.lidarHeight??.2285))
    })
    signals.geometry.setDrawRange(0,hits)
    frame(start)
  }
  canvas.ondblclick=()=>controls.reset(room.visible?home:mineHome)
  onResize(draw,viewport)
  function dispose(){
    pending?.abort()
    terrain?.dispose()
    cancelAnimationFrame(animation)
    cancelAnimationFrame(queued)
    release()
  }
  return {draw,update,canvas,dispose,retry:()=>switchScene(spec),toggle(){controls.radius=1;draw()}}
}
