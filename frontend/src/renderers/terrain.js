import * as T from 'three'
import {elevations} from '../services/scenes.js'

async function read(url,signal){
  const response=await fetch(url,{signal,cache:'no-cache'})
  if(!response.ok)throw Error('场景资源不可用')
  return response.arrayBuffer()
}

function dispose(root){
  const resources=new Set()
  root.traverse(node=>{
    if(node.geometry)resources.add(node.geometry)
    for(const material of [node.material].flat()){
      if(!material)continue
      resources.add(material)
      for(const value of Object.values(material))if(value?.isTexture)resources.add(value)
    }
  })
  root.removeFromParent()
  for(const resource of resources){
    resource.dispose()
    if(resource.isTexture)resource.image?.close?.()
  }
}

// A single mine can cover hundreds of metres. Share the original vertex
// attributes and partition only its indices so frustum culling stays local.
function tile(mesh){
  const {index,attributes}=mesh.geometry
  if(!index||index.count<300000)return
  const tiles=new Map(),p=new T.Vector3()
  for(let i=0;i<index.count;i+=3){
    p.fromBufferAttribute(attributes.position,index.getX(i))
    const key=Math.floor(p.x/12)*1024+Math.floor(p.y/12)
    if(!tiles.has(key))tiles.set(key,{indices:[],bounds:new T.Box3()})
    const part=tiles.get(key)
    for(let j=i;j<i+3;j++){
      const k=index.getX(j)
      part.indices.push(k)
      part.bounds.expandByPoint(p.fromBufferAttribute(attributes.position,k))
    }
  }
  for(const {indices,bounds} of tiles.values()){
    const g=new T.BufferGeometry()
    for(const [name,attr] of Object.entries(attributes))g.setAttribute(name,attr)
    g.setIndex(indices)
    g.boundingSphere=bounds.getBoundingSphere(new T.Sphere())
    if(mesh.geometry.index===index)mesh.geometry=g
    else mesh.add(new T.Mesh(g,mesh.material))
  }
}

// Build the same convex meshes and wall boxes used by Unitree MuJoCo.
async function loadDeck({boxes,wallHeight,decks},signal){
  const {ConvexGeometry}=await import('three/addons/geometries/ConvexGeometry.js')
  signal.throwIfAborted()
  const root=new T.Group()
  const material=new T.MeshStandardMaterial()
  function box(x,y,z,w,d,h){
    const mesh=new T.Mesh(new T.BoxGeometry(w,d,h),material)
    mesh.position.set(x,y,z)
    root.add(mesh)
  }
  const left=Math.min(...boxes.map(b=>b[0])),right=Math.max(...boxes.map(b=>b[2]))
  const bottom=Math.min(...boxes.map(b=>b[1])),top=Math.max(...boxes.map(b=>b[3]))
  box((left+right)/2,(bottom+top)/2,-.05,right-left,top-bottom,.1)
  for(const [x,y,u,v] of boxes)box((x+u)/2,(y+v)/2,wallHeight/2,u-x,v-y,wallHeight)
  const surfaces=decks.map(points=>{
    const mesh=new T.Mesh(new ConvexGeometry(points.map(p=>new T.Vector3(...p))),material)
    root.add(mesh)
    return mesh
  })
  const ray=new T.Raycaster()
  ray.ray.direction.set(0,0,-1)
  function floor(x,y){
    ray.ray.origin.set(x,y,wallHeight)
    return Math.max(0,ray.intersectObjects(surfaces,false)[0]?.point.z??0)
  }
  return terrainView(root,floor,null,signal)
}

export async function loadTerrain(spec,signal){
  if(spec.geometry)return loadDeck(spec.geometry,signal)
  const [model,heights,{GLTFLoader}]=await Promise.all([
    read(spec.model,signal),read(spec.terrain.url,signal),import('three/addons/loaders/GLTFLoader.js')
  ])
  signal.throwIfAborted()
  const floor=elevations(spec.terrain,heights)
  // Compiled GLBs use the simulator's right-handed XYZ coordinates in metres.
  // Everything must be embedded, including textures. No remote dependencies.
  const manager=new T.LoadingManager()
  manager.setURLModifier(url=>{
    if(!/^(blob:|data:)/.test(url))throw Error('模型包含外部引用')
    return url
  })
  const {scene:root}=await new GLTFLoader(manager).parseAsync(model,'')
  return terrainView(root,floor,new Float32Array(heights),signal)
}

function terrainView(root,floor,heights,signal){
  const meshes=[]
  const front=new T.Plane(),base=new T.Plane()
  root.traverse(node=>{
    if(!node.isMesh)return
    meshes.push(node)
    for(const material of [node.material].flat()){
      material.side=T.DoubleSide
      material.metalness=0
      material.roughness=1
      if(!material.vertexColors&&!material.map)material.color.setHex(0x938b82)
      material.clippingPlanes=[front,base]
      material.clipIntersection=true
    }
  })
  if(!meshes.length||signal.aborted){
    dispose(root)
    throw Error('场景缺少三角网格')
  }
  meshes.forEach(tile)
  const lamp=new T.PointLight(0xffedcc,4.5,12,1.65)
  const focus=new T.Vector3()
  root.add(lamp)
  // Cut away only the parts of the tunnel that would occlude the tracked
  // robot. Retain the sloping floor behind it. First-person stays uncut.
  function frame(camera,pose,lens){
    const [x,y,a]=pose.truth,z=pose.ground
    lamp.position.set(x+1.5*Math.cos(a),y+1.5*Math.sin(a),z+1.35)
    focus.set(x,y,z+.25)
    front.normal.copy(focus).sub(camera.position).normalize()
    front.constant=(lens==='first'?1e5:.69)-front.normal.dot(focus)
    base.normal.set(pose.dx,pose.dy,-1).normalize()
    base.constant=-base.normal.dot(focus.setZ(z+.09))
  }
  return {root,frame,floor,heights,dispose:()=>dispose(root)}
}

// The 2.5D base follows the floor normal. Joint angles still come from the
// AS2 kinematic rig. The attitude here is not a simulated IMU observation.
export function attitude(yaw,dx,dy){
  const x=Math.cos(yaw),y=Math.sin(yaw)
  const forward=new T.Vector3(x,y,x*dx+y*dy).normalize()
  const normal=new T.Vector3(-dx,-dy,1).normalize()
  const left=new T.Vector3().crossVectors(normal,forward)
  return new T.Quaternion().setFromRotationMatrix(new T.Matrix4().makeBasis(forward,left,normal))
}
