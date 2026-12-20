import {STLLoader} from 'three/addons/loaders/STLLoader.js'
import * as T from 'three'

// MuJoCo supplies world-space collision poses. Never reconstruct IK in the viewer.
function shape({type,size:[a,b,c]}) {
  if(type==='box')return new T.BoxGeometry(2*a,2*b,2*c)
  if(type==='capsule')return new T.CapsuleGeometry(a,2*b,8,20).rotateX(Math.PI/2)
  if(type==='cylinder')return new T.CylinderGeometry(a,a,2*b,24).rotateX(Math.PI/2)
  if(type==='sphere')return new T.SphereGeometry(a,24,12)
  if(type==='ellipsoid')return new T.SphereGeometry(1,24,12).scale(a,b,c)
}

function path(parent,color){
  const points=new Float32Array(600*3)
  const geometry=new T.BufferGeometry()
  geometry.setAttribute('position',new T.BufferAttribute(points,3))
  const line=new T.Line(geometry,new T.LineBasicMaterial({color}))
  line.frustumCulled=false
  parent.add(line)
  let count=0
  return (p,reset)=>{
    if(reset)count=0
    if(count===points.length){points.copyWithin(0,3);count-=3}
    points.set(p,count)
    count+=3
    geometry.attributes.position.needsUpdate=true
    geometry.setDrawRange(0,count/3)
  }
}

function orient(obj,q){
  if(q)obj.quaternion.set(q[1],q[2],q[3],q[0]).normalize()
  else obj.quaternion.identity()
}

export function manipulation(scene,surface,camera,draw,onTarget){
  const group=new T.Group()
  scene.add(group)
  const actual=new T.AxesHelper(.125), goal=new T.AxesHelper(.09)
  const handle=new T.Mesh(new T.SphereGeometry(.032,24,16),
    new T.MeshBasicMaterial({color:0xf57717,transparent:true,opacity:.85,depthTest:false}))
  handle.renderOrder=10
  const place=new T.Mesh(new T.RingGeometry(.045,.057,32),
    new T.MeshBasicMaterial({color:0x018764,side:T.DoubleSide,depthTest:false,transparent:true}))
  const reach=new T.Mesh(new T.SphereGeometry(1,32,16),
    new T.MeshBasicMaterial({color:0x187ce1,wireframe:true,opacity:.12,transparent:true,depthWrite:false}))
  const arrow=new T.ArrowHelper(new T.Vector3(1,0,0),new T.Vector3(),1,0x1668ce)
  group.add(actual,goal,handle,place,reach,arrow)
  const groundTrack=path(group,0x087b65)
  const observed=path(group,0x1462c6), requested=path(group,0xf57717)
  const meshes=[]
  const parts=new Map()
  let disposed=false
  const loader=new STLLoader()
  let redraw
  function schedule(){
    cancelAnimationFrame(redraw)
    redraw=requestAnimationFrame(()=>draw())
  }
  function bodyPart(name,pose,wire){
    const file=({piper_base_link:'base_link',left_finger:'link7',right_finger:'link8'})[name]||name
    if(!/^(base_link|link[1-8]|gripper_base)$/.test(file))return
    if(!parts.has(name)){
      const mesh=new T.Mesh(new T.BufferGeometry(),new T.MeshStandardMaterial({
        color:/link[23578]/.test(file)?0x3f536a:0xbdcedd,roughness:.54,metalness:.25
      }))
      group.add(mesh)
      parts.set(name,mesh)
      loader.load('/as2/piper/'+file+'.STL',geometry=>{
        if(disposed)return geometry.dispose()
        mesh.geometry.dispose()
        mesh.geometry=geometry
        schedule()
      },undefined,()=>{if(!disposed)surface.title='PiPER 网格加载失败，请检查本地资源'})
    }
    const mesh=parts.get(name)
    mesh.position.fromArray(pose)
    orient(mesh,pose.slice(3))
    mesh.material.wireframe=wire
  }
  let session, drag
  const ray=new T.Raycaster()
  function aim(e){
    const rect=surface.getBoundingClientRect()
    ray.setFromCamera(new T.Vector2((e.clientX-rect.left)*2/rect.width-1,1-(e.clientY-rect.top)*2/rect.height),camera)
  }
  function down(e){
    if(!group.visible||drag||e.button!==0)return
    aim(e)
    if(!ray.intersectObject(handle).length)return
    e.stopImmediatePropagation()
    const normal=e.shiftKey?camera.getWorldDirection(new T.Vector3()):new T.Vector3(0,0,1)
    if(e.shiftKey)normal.setZ(0).normalize()
    if(Math.abs(normal.dot(ray.ray.direction))<.025)return
    const plane=new T.Plane().setFromNormalAndCoplanarPoint(normal,handle.position)
    const offset=handle.position.clone().sub(ray.ray.intersectPlane(plane,new T.Vector3()))
    drag={plane,offset,vertical:e.shiftKey,id:e.pointerId}
    surface.setPointerCapture(e.pointerId)
  }
  function move(e){
    if(!drag||drag.id!==e.pointerId)return
    e.stopImmediatePropagation()
    aim(e)
    const hit=ray.ray.intersectPlane(drag.plane,new T.Vector3())
    if(!hit)return
    hit.add(drag.offset)
    if(drag.vertical)handle.position.z=hit.z
    else handle.position.copy(hit)
    goal.position.copy(handle.position)
    onTarget(handle.position.toArray())
    draw()
  }
  function end(e){
    if(drag?.id===e.pointerId)drag=null
  }
  surface.addEventListener('pointerdown',down,true)
  surface.addEventListener('pointermove',move,true)
  surface.addEventListener('lostpointercapture',end)
  function update(s,options){
    const p=s?.piper
    group.visible=!!p
    if(!p){session=null;drag=null;return}
    const reset=session!==s.instance
    if(reset)drag=null
    session=s.instance
    actual.position.fromArray(p.ee)
    orient(actual,p.quat)
    if(!drag)handle.position.fromArray(p.target||p.ee)
    goal.position.copy(handle.position)
    orient(goal,p.target_quat||p.quat)
    groundTrack([s.position_m[0],s.position_m[1],.004],reset)
    observed(p.ee,reset)
    requested(p.target||p.ee,reset)
    place.visible=!!p.place
    if(p.place)place.position.fromArray(p.place)
    const [vx,vy]=p.command??[0,0]
    const direction=new T.Vector3(vx,vy,0)
    const [w,x,y,z]=s.quaternion_wxyz
    direction.applyQuaternion(new T.Quaternion(x,y,z,w)).setZ(0)
    arrow.position.fromArray(s.position_m).setZ(.025)
    arrow.visible=direction.length()>.001
    arrow.setLength(direction.length()*1.4,.065,.04)
    arrow.setDirection(direction.normalize())
    reach.visible=!!options?.reach && !!p.links?.length
    if(reach.visible){
      const chain=[...p.links.slice(0,7),p.ee].map(a=>new T.Vector3(...a))
      reach.position.copy(chain[0])
      reach.scale.setScalar(chain.slice(1).reduce((d,v,i)=>d+v.distanceTo(chain[i]),0))
    }
    for(const [name,pose] of Object.entries(p.bodies||{}))bodyPart(name,pose,!!options?.wire)
    for(const mesh of meshes)if(mesh)mesh.visible=false
    p.geoms?.forEach((g,i)=>{
      const key=g.name+g.type+g.size.join(',')
      let mesh=meshes[i]
      if(mesh?.name!==key){
        if(mesh){
          group.remove(mesh)
          mesh.geometry.dispose()
          mesh.material.dispose()
        }
        const geometry=shape(g)
        if(!geometry)return
        const color=/object|cube|block/.test(g.name)?0xed9139:/table|desk|pickup|destination/.test(g.name)?0x9cabb7:
          /finger|grip|link[246]/.test(g.name)?0x344861:0xb4c3d7
        mesh=meshes[i]=new T.Mesh(geometry,new T.MeshStandardMaterial({color,roughness:.56,metalness:.17}))
        mesh.name=key
        group.add(mesh)
      }
      mesh.visible=!!options?.wire||/pickup|destination|block|camera|lidar/.test(g.name)
      mesh.position.fromArray(g.pos)
      orient(mesh,g.quat)
      mesh.material.wireframe=!!options?.wire
    })
  }
  return {update,dispose(){
    disposed=true
    cancelAnimationFrame(redraw)
    surface.removeEventListener('pointerdown',down,true)
    surface.removeEventListener('pointermove',move,true)
    surface.removeEventListener('lostpointercapture',end)
  }}
}
