import {watch} from 'vue'
import {darkView,viewBackground} from './viewTheme.js'
import * as T from 'three'
import {mixPose,posture} from './gait.js'
import {stage,groundGrid,orbit,vertices} from './scene.js'
import {attitude,loadTerrain} from './terrain.js'
import {arena,laserHit} from '../../simulation/scenes/scenes.js'
import {cellSize,sceneCloud} from './sceneVoxels.js'
import {voxelLayer} from './voxelLayer.js'
import {loadRig} from './twin.js'

// Accumulate only measured returns in the simulation world frame. Keep a
// bounded tail even during long surveys, and never mix runs or future frames.
function captureSweep(scene){
  const dots=new T.Points(new T.BufferGeometry(),new T.PointsMaterial({
    color:0x45b1dc,size:2.2,sizeAttenuation:false,transparent:true,opacity:.64,depthWrite:false,
  }))
  const rays=new T.LineSegments(new T.BufferGeometry(),new T.LineBasicMaterial({
    color:0x54e1d0,transparent:true,opacity:.13,depthWrite:false,
  }))
  dots.visible=rays.visible=false
  scene.add(dots,rays)
  let buffer,count=0,cursor=0,last
  return (s,position,hits,options)=>{
    const time=s?.elapsed??s?.t
    if(!last||!s||s.run!==last.run||s.active!==last.active||s.scene!==last.scene||s.sceneVersion!==last.sceneVersion||
        (s.elapsed==null)!==(last.elapsed==null)||time<(last.elapsed??last.t))cursor=count=0
    if(hits&&(s.active||s.elapsed!=null)&&(!count||time!==(last?.elapsed??last?.t))){
      buffer??=vertices(dots,32768).position
      for(let i=0;i<hits;i++){
        buffer.copyAt(cursor,position,i)
        cursor=(cursor+1)%buffer.count
      }
      count=Math.min(buffer.count,count+hits)
      buffer.needsUpdate=true
      dots.geometry.setDrawRange(0,count)
    }
    last=s
    dots.visible=!!(count&&options.showLaser&&options.showHistory)
    rays.visible=!!(hits&&options.showLaser)
    if(!rays.visible)return
    const [x,y]=s.truth,z=(s.ground??0)+(s.lidarHeight??.2285)
    const segments=vertices(rays,Math.ceil(hits/4)*2).position
    for(let i=0,j=0;i<hits;i+=4){
      segments.setXYZ(j++,x,y,z)
      segments.copyAt(j++,position,i)
    }
  }
}

// Only interpolate the display. Telemetry, recording and control retain the measured samples.
export function poseStream(){
  let target,from,start,duration=0,period=100,physical
  const a=new T.Quaternion(),b=new T.Quaternion()
  function at(now){
    // Carry the last 30% into a smooth stop if a poll misses a sample.
    // The cubic joins the linear segment at matching speed and ends at zero speed.
    const t=duration?Math.max(0,(now-start)/duration):1.6
    const f=t<=.7?t:1-.3*Math.max(0,(1.6-t)/.9)**3
    let pose
    if(physical){
      const position=target.position_m.map((v,i)=>from.position[i]+(v-from.position[i])*f)
      const joints=target.angles.map((v,i)=>from.joints[i]+(v-from.joints[i])*f)
      const q=a.copy(from.orientation).slerp(b,f)
      pose={position,joints,orientation:q.clone(),height:position[2],truth:mixPose(from.truth,target.truth,f)}
    }else pose=posture(target,from,f)
    pose.ground=target.ground
    if(Number.isFinite(from.ground)&&Number.isFinite(target.ground))
      pose.ground=from.ground+(target.ground-from.ground)*f
    pose.moving=f<1
    return pose
  }
  function push(s,now,snap){
    const measured=!!(s.angles?.length===12&&s.position_m&&s.quaternion_wxyz)
    const dt=s.t-target?.t
    const continuous=!snap&&target&&measured===physical&&s.run===target.run&&s.scene===target.scene&&
      s.sceneVersion===target.sceneVersion&&(s.elapsed==null)===(target.elapsed==null)&&dt>=0&&dt<.6&&now-start<600
    if(continuous&&dt===0)return
    if(continuous){
      from=at(now)
      // Smooth varying delivery intervals, without extrapolating past a stopped stream.
      period=.75*period+.25*(now-start)
      duration=Math.min(150,Math.max(40,period*1.3))
    }else{
      period=100
      duration=0
    }
    physical=measured
    if(physical){
      const [w,x,y,z]=s.quaternion_wxyz
      b.set(x,y,z,w).normalize()
    }
    if(!continuous)from=physical?{position:s.position_m,joints:s.angles,orientation:b.clone(),truth:s.truth,ground:s.ground}:s
    target=s
    start=now
  }
  return {push,at}
}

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
  const grid=groundGrid(scene,32,64,0x34526d,0x213950)
  grid.visible=false
  const sweep=captureSweep(scene)
  const voxels=voxelLayer(scene), cloud=sceneCloud()
  const scanBackground=new T.Color(0x101f34),mineBackground=new T.Color(0x263445)
  const sole=-rig.feet[0].geometry.boundingBox.min.z
  const stream=poseStream()
  let pose,animation,queued,next
  scene.add(rig.root)
  const shade=new T.Mesh(new T.CircleGeometry(.44,48),new T.MeshBasicMaterial({color:0x344a62,transparent:true,opacity:.17}))
  shade.scale.y=.54;scene.add(shade)
  const crate=new T.Mesh(new T.BoxGeometry(.68,.68,1),new T.MeshStandardMaterial({color:0xe7803b}))
  scene.add(crate)
  const signals=new T.Points(new T.BufferGeometry(),new T.PointsMaterial({color:0x00a993,size:.04}))
  const reference=trajectory(0xf5b741,.08)
  const route=trajectory(0x125ee4,.105),history=trajectory(0x078ca5,.12)
  const goal=new T.Mesh(new T.RingGeometry(.14,.22,36),new T.MeshBasicMaterial({color:0xf18a18,side:T.DoubleSide}))
  scene.add(signals,goal)
  const home=[-2.38,.85,1],mineHome=[-2.99,.43,1]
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
    const line=new T.Mesh(new T.BufferGeometry(),new T.MeshBasicMaterial({color,side:T.DoubleSide}))
    line.frustumCulled=false
    scene.add(line)
    return (points=[])=>{
      const {position}=vertices(line,Math.max(0,points.length-1)*6)
      let count=0,previous
      for(const [x,y,height] of points){
        const z=height??floor(x,y)
        if(z==null){previous=null;continue}
        if(previous){
          const [u,v,h]=previous
          const scale=.026/Math.max(1e-6,Math.hypot(x-u,y-v))
          const a=(y-v)*scale,b=(u-x)*scale
          position.setXYZ(count++,u+a,v+b,h)
          position.setXYZ(count++,u-a,v-b,h)
          position.setXYZ(count++,x+a,y+b,z+dz)
          position.setXYZ(count++,x+a,y+b,z+dz)
          position.setXYZ(count++,u-a,v-b,h)
          position.setXYZ(count++,x-a,y-b,z+dz)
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
    scene.background=room.visible?null:mineBackground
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
    const scanning=ui.task!=='operate'&&ui.space&&(state.cloud||state.scan?.length)
    const r=controls.radius*(scanning?(terrain?5.6:7.6):2.05)*Math.max(1,.71/camera.aspect)
    rig.root.visible=shade.visible=ui.lens!=='first'&&(ui.task==='operate'||ui.options?.showRobot!==false)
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
    cancelAnimationFrame(animation)
    queued=requestAnimationFrame(now=>{
      queued=null
      present(next.s,next.t,next.snap,now)
    })
  }
  function present(s,target,snap,start){
    if(s?.simBase&&s.pose)s={...s,truth:s.pose}
    const item=ui.scene||arena
    if(item!==spec){snap=true;switchScene(item)}
    state=s
    cancelAnimationFrame(animation)
    const physical=s?.angles?.length===12&&s.position_m&&s.quaternion_wxyz
    if(!physical&&!s?.motion)return
    stream.push(s,start,snap||canvas.parentElement.id!=='view')
    function frame(now){
      pose=stream.at(now)
      const [x,y,a]=pose.truth
      pose.ground??=floor(x,y)??0
      const [dx,dy]=s.slope||[0,0]
      pose.dx=dx
      pose.dy=dy
      const q=attitude(a,dx,dy)
      if(physical){
        const {w,x,y,z}=pose.orientation
        rig.pose([w,x,y,z],pose.joints,pose.position)
      }
      else rig.pose([q.w,q.x,q.y,q.z],pose.joints,[x,y,pose.ground+(pose.height+sole)*Math.hypot(dx,dy,1)])
      shade.position.set(x,y,pose.ground+.014)
      shade.quaternion.copy(q)
      draw()
      if(terrain&&canvas.dataset.scene!==item.id)canvas.dataset.scene=item.id
      if(pose.moving)animation=requestAnimationFrame(frame)
    }
    const indoor=item.id===arena.id
    // A mine's projected height is unknown until its terrain is ready.
    const cloudSetting=ui.task==='capture'?ui.options.captureCloud:ui.options.navCloud
    const cloudView=ui.task!=='operate'&&cloudSetting!==false
    const capture=cloudView&&ui.task==='capture'&&s.scan?.length&&(indoor||!!terrain)
    const display=cloudView?s:{}
    const liveCloud=display.previewXYZ
    const batch=cloud(display,ui.options.showHistory)
    if(batch){
      voxels.paint(batch.xyz,cellSize,batch.offset)
      canvas.dataset.voxels=batch.xyz.length/3
    }
    voxels.show(cloudView&&(cloudSetting??!!ui.options.showLaser))
    const isolated=!!(capture||liveCloud||display.cloud)&&!ui.options.showModel
    scene.background=isolated?scanBackground:indoor?null:mineBackground
    room.visible=indoor&&!isolated
    if(terrain)terrain.root.visible=!isolated
    grid.visible=!!(isolated&&indoor)
    if(!walls&&indoor&&s.walls?.length){s.walls.forEach(b=>add(...b));walls=true}
    const [x,y,a]=s.truth

    crate.visible=!!s.crate
    if(s.crate)crate.position.set(...s.crate,(floor(...s.crate)??0)+.5)
    const goalZ=target?floor(...target):null
    goal.visible=goalZ!=null
    if(goal.visible)goal.position.set(target[0],target[1],goalZ+.045)
    reference(s.scanPlanner?.reference||s.reference||[])
    route(ui.options?.showPlan===false?[]:s.scanPlanner?.spline||s.path)
    history(ui.options?.showTrail===false?[]:s.trail)
    const scan=!capture&&ui.options?.showLaser===false?[]:s.scan||[]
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
    signals.visible=!liveCloud&&hits>0&&ui.options?.showLaser!==false
    signals.material.color.setHex(isolated?0x42f9ce:0x00a993)
    signals.material.size=capture?.058:.04
    sweep(capture&&!liveCloud?s:null,position,capture&&!liveCloud?hits:0,ui.options)
    frame(start)
  }
  canvas.ondblclick=()=>controls.reset(spec?.id===arena.id?home:mineHome)
  const stopTheme=watch(darkView,dark=>{
    scanBackground.set(viewBackground.value)
    mineBackground.setHex(dark?0x263445:0xe1eaf4)
    renderer.setClearColor(dark?0x18222e:0xdce7f2)
    draw()
  },{immediate:true})
  onResize(draw,viewport)
  function dispose(){
    stopTheme()
    pending?.abort()
    terrain?.dispose()
    cancelAnimationFrame(animation)
    cancelAnimationFrame(queued)
    release()
  }
  return {draw,update,canvas,dispose,reset:canvas.ondblclick,retry:()=>switchScene(spec),toggle(){controls.radius=1;draw()}}
}
