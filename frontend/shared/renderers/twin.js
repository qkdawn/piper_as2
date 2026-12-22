import {manipulation} from './manipulation.js'
import * as T from 'three'
import {stage,groundGrid,orbit} from './scene.js'

export const jointName=i=>['右前','左前','右后','左后'][Math.floor(i/3)]+' · '+['髋','大腿','小腿'][i%3]

// The rig's motor indices follow jointpos in the matching AS2 MJCF, not URDF file order.
export async function loadRig(){
  async function load(path,json=false){
    const res=await fetch(path)
    if(!res.ok)throw Error(path)
    return json?res.json():res.arrayBuffer()
  }
  const [config,data]=await Promise.all([load('/as2/rig.json',true),load('/as2/model.bin')])
  return assemble(config.links,data)
}

export function assemble(links,buffer){
  const nodes={},drives=[],feet=[],legs=[]
  const corners=[]
  const materials={}
  for(const [key,color] of Object.entries({base:0xc5d1df,hip:0x445469,thigh:0x8d9fb2,calf:0x334659,foot:0x192738})){
    materials[key]=new T.MeshStandardMaterial({color,metalness:.26,roughness:.58,flatShading:true})
  }
  for(const [name,part] of Object.entries(links)){
    const g=new T.BufferGeometry()
    g.setAttribute('position',new T.BufferAttribute(new Float32Array(buffer,part.offset,part.vertices*3),3))
    g.setIndex(new T.BufferAttribute(new Uint32Array(buffer,part.offset+part.vertices*12,part.indices),1))
    g.computeBoundingSphere()
    g.computeBoundingBox()
    const type=name==='base_link'?'base':name.split('_')[1]
    const node=nodes[name]=new T.Mesh(g,materials[type])
    node.name=name
    const {min,max}=g.boundingBox
    for(const x of [min.x,max.x])for(const y of [min.y,max.y])for(const z of [min.z,max.z]){
      corners.push({node,local:new T.Vector3(x,y,z),world:new T.Vector3()})
    }
    if(type==='foot')feet.push(node)
    if(part.parent)legs.push(node)
    if(part.axis)drives[part.motor]={node,axis:new T.Vector3(...part.axis)}
  }
  for(const [name,part] of Object.entries(links)){
    if(!part.parent)continue
    nodes[part.parent].add(nodes[name])
    nodes[name].position.fromArray(part.xyz)
  }
  const root=nodes.base_link
  function pose(q,angles,position){
    if(position)root.position.fromArray(position)
    else root.position.set(0,0,0)
    root.visible=!!q||!!angles
    if(q)root.quaternion.set(q[1],q[2],q[3],q[0]).normalize()
    else root.quaternion.identity()
    for(const node of legs)node.visible=!!angles
    if(angles)drives.forEach(({node,axis},i)=>node.quaternion.setFromAxisAngle(axis,angles[i]))
    root.updateMatrixWorld(true)
    for(const p of corners)p.world.copy(p.local).applyMatrix4(p.node.matrixWorld)
  }
  // Fit the projected link bounds, including the nearer legs in the perspective view.
  function fit(camera,target,aspect){
    const inv=camera.quaternion.clone().invert(),v=new T.Vector3()
    const scale=.90*Math.tan(T.MathUtils.degToRad(camera.fov/2))
    let r=.82
    for(const p of corners){
      if(!p.node.visible)continue
      v.copy(p.world).sub(target).applyQuaternion(inv)
      r=Math.max(r,v.z+Math.max(Math.abs(v.x)/aspect,Math.abs(v.y))/scale)
    }
    return r
  }
  return {root,drives,feet,pose,fit}
}

export function floor(scene,{dark=false}={}){
  const grid=groundGrid(scene,4,40,0xb0c4d6,0xcbdbe8)
  grid.material.transparent=true
  const canvas=document.createElement('canvas')
  canvas.width=canvas.height=128
  const ctx=canvas.getContext('2d'),radial=ctx.createRadialGradient(64,64,0,64,64,64)
  const shade='#111f32'
  radial.addColorStop(0,shade);radial.addColorStop(1,shade+'00')
  ctx.fillStyle=radial;ctx.fillRect(0,0,128,128)
  const texture=new T.CanvasTexture(canvas)
  function shadow(w,h,opacity){
    const obj=new T.Mesh(new T.PlaneGeometry(w,h),new T.MeshBasicMaterial({
      map:texture,transparent:true,opacity,depthWrite:false
    }))
    scene.add(obj)
    return obj
  }
  const main=shadow(.88,.54,dark ? .85 : .23),pads=Array.from({length:4},()=>shadow(.16,.12,.48))
  function setDark(on){
    grid.material.opacity=on ? .25 : .56
    grid.material.color.setScalar(on ? .32 : 1)
    main.material.opacity=on ? .85 : .23
    main.material.color.setScalar(on ? .12 : 1)
  }
  setDark(dark)
  function place(feet,active,position){
    const xyz=feet.map(node=>node.getWorldPosition(new T.Vector3()))
    // Display reference plane at lowest sole. This is not measured terrain or odometry.
    const z=position?0:active?Math.min(...xyz.map(p=>p.z))-.027:-.32
    grid.position.z=z
    main.visible=!!active;main.position.set(position?.[0]??0,position?.[1]??0,z+.001)
    pads.forEach((p,i)=>{
      p.visible=!!active
      p.position.set(xyz[i].x,xyz[i].y,z+.002)
      p.material.opacity=.52*Math.exp(-Math.max(0,xyz[i].z-z-.027)*25)
    })
    return z
  }
  return Object.assign(place,{setDark})
}

export function body(host,ui,{dark=false,physical,previewJoints,onTarget}){
  const {dom,scene,camera,draw,onResize,dispose,canvas:surface}=stage(host,{bg:0xecf3fa})
  const plane=floor(scene,{dark})
  let arm,combined=false
  scene.background=new T.Color(dark?0x17202e:0xecf3fa)
  scene.fog=new T.FogExp2(scene.background,.22)
  function setDark(on){
    scene.background.setHex(on?0x17202e:0xecf3fa)
    scene.fog.color.copy(scene.background)
    plane.setDark(on)
    view()
  }
  const key=new T.DirectionalLight(0xfffbef,2.4),rim=new T.DirectionalLight(0xc5deff,2.2)
  key.position.set(.8,-1,2);rim.position.set(-2,1,1)
  scene.add(key,rim,new T.HemisphereLight(0xffffff,0xaabbd5,1.8))
  const presets=[[ -.99,.34 ],[0,.04],[-Math.PI/2,.04],[-Math.PI/2,Math.PI/2-.001]]
  let rig,angles,q,position,focusZ=-.08,chosen=-1
  const dots=[],ray=new T.Raycaster()
  const controls=orbit(surface,view,{home:[...presets[0],1],tilt:[-1.52,1.569],range:[1/3.8,1/.42],
    rotated:()=>ui.view=4,hover})
  function view(){
    const aspect=dom.clientWidth/Math.max(dom.clientHeight,1)
    const target=combined?new T.Vector3(.14,0,.48):new T.Vector3(0,0,focusZ)
    if(combined&&ui.follow){
      target.x+=position[0]
      target.y+=position[1]
    }
    const direction=controls.offset(1)
    camera.position.copy(target).add(direction)
    camera.lookAt(target)
    const r=(physical&&position?Math.max(combined?2.05:1.6,1.28/Math.max(.35,aspect)):(rig?.fit(camera,target,Math.max(.1,aspect))||1))*controls.radius
    camera.position.copy(target).addScaledVector(direction,r)
    draw()
  }
  function preset(i){
    ui.view=i;controls.reset([...presets[i],1])
  }
  preset(0)
  onResize(view)
  function highlight(i){
    chosen=angles?i:-1
    dots.forEach((d,n)=>{
      d.visible=!!angles&&(ui.markers||n===chosen)
      d.material.color.setHex(n===chosen?0xec672f:0x1465ec)
      d.scale.setScalar(n===chosen?1.35:1)
    })
    ui.detail=chosen<0?'':jointName(chosen)+'　'+(angles[chosen]*180/Math.PI).toFixed(1)+'°'
  }
  function hover(e){
    if(ui.markers&&angles&&rig){
      ray.setFromCamera(new T.Vector2(2*e.offsetX/dom.clientWidth-1,1-2*e.offsetY/dom.clientHeight),camera)
      const i=dots.indexOf(ray.intersectObjects(dots,false)[0]?.object)
      if(i!==chosen){highlight(i);draw()}
    }
  }
  surface.onpointerleave=()=>{if(chosen!==-1){highlight(-1);draw()}}
  function apply(){
    if(!rig)return
    const pose=angles||previewJoints
    rig.pose(q,pose,position)
    const z=plane(rig.feet,pose,position)
    focusZ=physical&&position ? .31 : (z+.125)*.5
    highlight(chosen)
    ui.message=!q&&!pose?'等待机身姿态和关节数据':''
    ui.count=angles?(q?'12 / 12 关节':'12 关节 · 姿态未知'):(q?(previewJoints?'关节示意':'仅机身 · 缺关节数据'):'')
    ui.hasJoints=!!angles
    view()
  }
  let closed=false
  loadRig().then(model=>{
    if(closed)return
    rig=model
    scene.add(rig.root)
    const sphere=new T.SphereGeometry(.011,16,10)
    for(const {node} of rig.drives){
      const dot=new T.Mesh(sphere,new T.MeshBasicMaterial({depthTest:false,transparent:true,opacity:.92}))
      dot.renderOrder=5;node.add(dot);dots.push(dot)
    }
    apply()
  }).catch(err=>{if(closed)return;ui.message='AS2 模型加载失败，请刷新重试';console.error(err)})
  function update(quaternion,motors,xyz=null,state=null,options=null){
    if(closed)return
    q=quaternion
    position=xyz
    combined=!!state?.piper
    if(combined&&!arm)arm=manipulation(scene,surface,camera,draw,onTarget)
    arm?.update(state,options)
    const values=Array.isArray(motors)?motors.slice(0,12).map(x=>x?.q):[]
    angles=values.length===12&&values.every(Number.isFinite)&&(physical||values.some(Boolean))?values:null
    apply()
  }
  function release(){
    closed=true
    arm?.dispose()
    dispose()
  }
  return {update, preset, setDark, dispose:release, toggleFollow(){
    ui.follow=!ui.follow
    view()
  }, toggleMarkers(){
    ui.markers=!ui.markers
    highlight(-1)
    draw()
  }}
}
