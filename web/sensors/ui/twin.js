import * as T from './three.module.min.js'
import {viewport} from './scene.js'

const el=id=>document.getElementById(id)
export const jointName=i=>['右前','左前','右后','左后'][Math.floor(i/3)]+' · '+['髋','大腿','小腿'][i%3]

// The rig's motor indices follow jointpos in the matching AS2 MJCF, not URDF file order.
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

function floor(scene){
  const grid=new T.GridHelper(4,40,0xb0c4d6,0xcbdbe8)
  grid.rotation.x=Math.PI/2
  grid.material.transparent=true;grid.material.opacity=.56
  const canvas=document.createElement('canvas')
  canvas.width=canvas.height=128
  const ctx=canvas.getContext('2d'),radial=ctx.createRadialGradient(64,64,0,64,64,64)
  radial.addColorStop(0,'#163044');radial.addColorStop(1,'#16304400')
  ctx.fillStyle=radial;ctx.fillRect(0,0,128,128)
  const texture=new T.CanvasTexture(canvas)
  function shadow(w,h,opacity){
    const obj=new T.Mesh(new T.PlaneGeometry(w,h),new T.MeshBasicMaterial({
      map:texture,transparent:true,opacity,depthWrite:false
    }))
    scene.add(obj)
    return obj
  }
  const main=shadow(.88,.54,.23),pads=Array.from({length:4},()=>shadow(.16,.12,.48))
  scene.add(grid)
  return (feet,active,position)=>{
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
}

export function body({physical=false}={}){
  const {dom,scene,camera,draw,renderer}=viewport('robot',[.65,-1,.38],0xecf3fa)
  const surface=renderer.domElement, plane=floor(scene)
  scene.fog=new T.FogExp2(0xecf3fa,.22)
  const key=new T.DirectionalLight(0xfffbef,2.4),rim=new T.DirectionalLight(0xc5deff,2.2)
  key.position.set(.8,-1,2);rim.position.set(-2,1,1)
  scene.add(key,rim,new T.HemisphereLight(0xffffff,0xaabbd5,1.8))
  const msg=el('robotMsg'),views=el('viewpoint'),markers=el('markers')
  const presets=[[ -.99,.34 ],[0,.04],[-Math.PI/2,.04],[-Math.PI/2,Math.PI/2-.001]]
  let az,tilt,drag,rig,angles,q,position,zoom=1,focusZ=-.08,chosen=-1,failed=false,show=false
  const dots=[],ray=new T.Raycaster()
  function view(){
    const aspect=dom.clientWidth/Math.max(dom.clientHeight,1)
    const target=new T.Vector3(0,0,focusZ)
    const direction=new T.Vector3(Math.cos(az)*Math.cos(tilt),Math.sin(az)*Math.cos(tilt),Math.sin(tilt))
    camera.position.copy(target).add(direction)
    camera.lookAt(target)
    const r=(physical?Math.max(1.6,1.28/Math.max(.35,aspect)):(rig?.fit(camera,target,Math.max(.1,aspect))||1))/zoom
    camera.position.copy(target).addScaledVector(direction,r)
    draw()
  }
  function preset(i){
    views.selectedIndex=i;[az,tilt]=presets[i];zoom=1;view()
  }
  views.onchange=()=>preset(views.selectedIndex)
  el('homeView').onclick=()=>preset(0)
  preset(0)
  new ResizeObserver(view).observe(dom)
  function expand(on){
    el('twin').classList.toggle('expanded',on)
    el('enlarge').textContent=on?'收起':'放大'
    el('enlarge').setAttribute('aria-pressed',String(on))
  }
  el('enlarge').onclick=()=>expand(!el('twin').classList.contains('expanded'))
  document.addEventListener('keydown',e=>{if(e.key==='Escape')expand(false)})
  surface.onwheel=e=>{
    e.preventDefault()
    zoom=T.MathUtils.clamp(zoom*Math.exp(-e.deltaY*.001),.42,3.8);view()
  }
  surface.onpointerdown=e=>{
    surface.setPointerCapture(e.pointerId);drag=[e.clientX,e.clientY]
  }
  surface.onlostpointercapture=surface.onpointerup=()=>{drag=null}
  function highlight(i){
    chosen=angles?i:-1
    dots.forEach((d,n)=>{
      d.visible=!!angles&&(show||n===chosen)
      d.material.color.setHex(n===chosen?0xec672f:0x1465ec)
      d.scale.setScalar(n===chosen?1.35:1)
    })
    el('jointDetail').textContent=chosen<0?'':jointName(chosen)+'　'+(angles[chosen]*180/Math.PI).toFixed(1)+'°'
  }
  surface.onpointermove=e=>{
    if(drag){
      az-=(e.clientX-drag[0])*.009
      tilt=T.MathUtils.clamp(tilt+(e.clientY-drag[1])*.009,-1.52,1.569)
      drag=[e.clientX,e.clientY];views.selectedIndex=4;view()
    }else if(show&&angles&&rig){
      ray.setFromCamera(new T.Vector2(2*e.offsetX/dom.clientWidth-1,1-2*e.offsetY/dom.clientHeight),camera)
      const i=dots.indexOf(ray.intersectObjects(dots,false)[0]?.object)
      if(i!==chosen){highlight(i);draw()}
    }
  }
  surface.onpointerleave=()=>{if(chosen!==-1){highlight(-1);draw()}}
  markers.onclick=()=>{
    show=!show;markers.setAttribute('aria-pressed',String(show));highlight(-1);draw()
  }
  function apply(){
    if(!rig||failed)return
    rig.pose(q,angles,position)
    const z=plane(rig.feet,angles,position)
    focusZ=physical ? .31 : (z+.125)*.5
    highlight(chosen)
    msg.textContent=!q&&!angles?'等待机身姿态和关节数据':''
    el('jointCount').textContent=angles?(q?'12 / 12 关节':'12 关节 · 姿态未知'):(q?'仅机身 · 缺关节数据':'')
    markers.disabled=!angles
    view()
  }
  async function load(path,json=false){
    const res=await fetch(path)
    if(!res.ok)throw Error(path)
    return json?res.json():res.arrayBuffer()
  }
  Promise.all([load('/as2/rig.json',true),load('/as2/model.bin')]).then(([config,data])=>{
    rig=assemble(config.links,data)
    scene.add(rig.root)
    const sphere=new T.SphereGeometry(.011,16,10)
    for(const {node} of rig.drives){
      const dot=new T.Mesh(sphere,new T.MeshBasicMaterial({depthTest:false,transparent:true,opacity:.92}))
      dot.renderOrder=5;node.add(dot);dots.push(dot)
    }
    apply()
  }).catch(err=>{failed=true;msg.textContent='AS2 模型加载失败，请刷新重试';console.error(err)})
  return (quaternion,motors,xyz=null)=>{
    q=quaternion
    position=xyz
    const values=Array.isArray(motors)?motors.slice(0,12).map(x=>x?.q):[]
    angles=values.length===12&&values.every(Number.isFinite)&&(physical||values.some(Boolean))?values:null
    apply()
  }
}
