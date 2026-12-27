import * as T from 'three'
import {OrbitControls} from 'three/addons/controls/OrbitControls.js'
import {stage} from '../../shared/renderers/scene.js'

// Live frames and exported frames both carry little-endian XYZ + sRGB.
export function unpackRgb(bytes){
  if(!bytes.length||bytes.length%15)throw Error('真彩点云长度无效')
  const view=new DataView(bytes.buffer,bytes.byteOffset,bytes.byteLength)
  const xyz=new Float32Array(bytes.length/5),rgb=new Uint8Array(xyz.length)
  const bits=new Uint32Array(xyz.buffer)
  for(let j=0,pos=0;j<xyz.length;j+=3,pos+=15){
    bits[j]=view.getUint32(pos,true)
    bits[j+1]=view.getUint32(pos+4,true)
    bits[j+2]=view.getUint32(pos+8,true)
    rgb[j]=bytes[pos+12]
    rgb[j+1]=bytes[pos+13]
    rgb[j+2]=bytes[pos+14]
  }
  if(!xyz.every(Number.isFinite))throw Error('真彩点云坐标无效')
  return {xyz,rgb}
}

// One JSON line, then [exposure ns u64, number of points u32, XYZ f32 + RGB u8].
// HTTP chunks do not necessarily end on message boundaries.
export async function readRgb(response,onHeader,onFrame){
  if(!response.ok)throw Error('未找到真彩回放文件')
  let tail=new Uint8Array(),header,first,last,frames=0
  for await(const chunk of response.body){
    const bytes=new Uint8Array(tail.length+chunk.length)
    bytes.set(tail)
    bytes.set(chunk,tail.length)
    let pos=0
    if(!header){
      pos=bytes.indexOf(10)+1
      if(!pos){tail=bytes;continue}
      header=JSON.parse(new TextDecoder().decode(bytes.subarray(0,pos)))
      if(header.format!=='AS2-XYZRGB-1'||!Number.isInteger(header.frames)||header.frames<1||
        !Number.isFinite(header.duration)||header.duration<0)throw Error('真彩回放格式不匹配')
      onHeader(header)
    }
    const view=new DataView(bytes.buffer)
    while(pos+12<=bytes.length){
      const stamp=view.getBigUint64(pos,true),count=view.getUint32(pos+8,true)
      if(!count||(last!==undefined&&stamp<=last)||frames>=header.frames)throw Error('真彩点云帧序列无效')
      if(pos+12+count*15>bytes.length)break
      first??=stamp
      last=stamp
      pos+=12
      onFrame({time:Number(stamp-first)/1e9,...unpackRgb(bytes.subarray(pos,pos+count*15))})
      pos+=count*15
      frames++
    }
    tail=bytes.subarray(pos)
  }
  if(tail.length||frames!==header?.frames||Number(last-first)/1e9!==header.duration)
    throw Error('真彩回放数据不完整')
}

export function rgbScene(host,meta){
  const world=stage(host,{bg:0,near:.01})
  const {camera,scene,canvas}=world
  let rendering,dirty=false
  const draw=()=>{
    if(dirty)return
    dirty=true
    rendering=requestAnimationFrame(()=>{
      dirty=false
      world.draw()
      meta.onDraw?.()
    })
  }
  const transform=a=>new T.Matrix4().compose(new T.Vector3().fromArray(a),
    new T.Quaternion().fromArray(a,3).normalize(),new T.Vector3(1,1,1))
  // Express the original camera_init points in the first optical view. The
  // OpenCV camera looks along +Z with +Y down, WebGL along -Z with +Y up.
  const cloud=new T.Group()
  cloud.matrixAutoUpdate=false
  const live=!!meta.level
  if(live){
    // camera_init -> levelled AS2 (+X forward, +Y left, +Z up) -> WebGL.
    const basis=new T.Matrix4().set(0,-1,0,0, 0,0,1,0, -1,0,0,0, 0,0,0,1)
    cloud.matrix.multiplyMatrices(basis,transform([0,0,0,...meta.level]))
  }else{
    cloud.matrix.multiplyMatrices(transform(meta.firstPose),transform(meta.bodyFromOptical)).invert()
    cloud.matrix.premultiply(new T.Matrix4().makeRotationX(Math.PI))
  }
  scene.add(cloud)
  camera.up.set(0,1,0)
  const controls=new OrbitControls(camera,canvas)
  controls.addEventListener('change',draw)
  const fov=live?48:2*Math.atan(meta.size[1]/(2*meta.intrinsics[1]))*180/Math.PI
  // One physical pixel with unmodified sRGB bytes, independent of camera distance.
  const history=new T.ShaderMaterial({
    defines:{LINEAR_RGB:meta.linear?1:0},
    vertexShader:`attribute vec3 rgb; varying vec3 tint;
      void main(){
        tint=rgb;
        vec4 p=modelViewMatrix*vec4(position,1.);
        gl_Position=projectionMatrix*p;
        gl_PointSize=1.;
      }`,
    fragmentShader:`varying vec3 tint;
      void main(){
        gl_FragColor=vec4(tint,1.);
        #if LINEAR_RGB
          #include <colorspace_fragment>
        #endif
      }`
  })
  const red=new T.PointsMaterial({color:0xef2929,size:4/world.renderer.getPixelRatio(),sizeAttenuation:false,depthWrite:false})
  const scans=[]
  let overlay
  let current=-1,autoFit=live,following=false
  let focus=null,extent=0
  const bounds=new T.Box3()
  controls.addEventListener('start',()=>{autoFit=false})
  function frameMap(reset=false){
    if(bounds.isEmpty()||!host.clientWidth||!host.clientHeight)return
    const aspect=Math.min(1,host.clientWidth/host.clientHeight)
    // Anchor the initial overview. Only retreat if new returns would leave
    // the frustum. Orbit/pan/zoom transfers framing entirely to the operator.
    if(!extent||reset){
      bounds.getCenter(controls.target)
      extent=0
    }
    const direction=new T.Vector3(.65,.68,1).normalize()
    const right=new T.Vector3().crossVectors(camera.up,direction).normalize()
    const up=new T.Vector3().crossVectors(direction,right)
    const tan=Math.tan(camera.fov*Math.PI/360)
    let required=0
    for(const x of [bounds.min.x,bounds.max.x])for(const y of [bounds.min.y,bounds.max.y])
      for(const z of [bounds.min.z,bounds.max.z]){
        const p=new T.Vector3(x,y,z).sub(controls.target)
        const side=Math.max(Math.abs(p.dot(right))/aspect,Math.abs(p.dot(up)))
        required=Math.max(required,p.dot(direction)+Math.max(camera.near,side/tan))
      }
    if(required<=extent)return
    extent=required+camera.near
    camera.far=Math.max(camera.far,extent+bounds.getSize(new T.Vector3()).length())
    camera.position.copy(direction).multiplyScalar(extent).add(controls.target)
    controls.update()
  }
  // Fit the actual returns against both pairs of frustum planes. A sphere
  // around the world AABB leaves a mostly empty view for a narrow scan.
  function fit(){
    const vertical=Math.tan(camera.fov*Math.PI/360)
    const horizontal=vertical*host.clientWidth/host.clientHeight
    const rotation=new T.Matrix4().lookAt(new T.Vector3(.52,-.025,1),new T.Vector3(),camera.up)
    const view=rotation.clone().transpose().multiply(cloud.matrix)
    const p=new T.Vector3()
    let left=Infinity,right=-Infinity,top=-Infinity,bottom=Infinity
    let near=-Infinity,far=Infinity
    for(const scan of scans){
      const points=scan.geometry.attributes.position
      for(let i=0;i<points.count;i++){
        p.fromBufferAttribute(points,i).applyMatrix4(view)
        near=Math.max(near,p.z)
        far=Math.min(far,p.z)
        left=Math.min(left,p.x-horizontal*p.z)
        right=Math.max(right,p.x+horizontal*p.z)
        bottom=Math.min(bottom,p.y-vertical*p.z)
        top=Math.max(top,p.y+vertical*p.z)
      }
    }
    const depth=Math.max((right-left)/(2*horizontal),(top-bottom)/(2*vertical),near)
    controls.target.set((left+right)/2,(bottom+top)/2,(near+far)/2)
    camera.position.copy(controls.target)
    camera.position.z=depth+Math.max(2*camera.near,(depth-controls.target.z)*.1)
    camera.position.applyMatrix4(rotation)
    controls.target.applyMatrix4(rotation)
  }
  function reset(overview=false){
    camera.fov=overview?48:fov
    if(live){
      following=false
      autoFit=true
      frameMap(true)
    }else if(overview){
      fit()
    }else{
      camera.position.set(0,0,0)
      const center=scans[0].geometry.boundingSphere.center.clone().applyMatrix4(cloud.matrix)
      controls.target.set(0,0,center.z)
    }
    controls.update()
    draw()
  }
  world.onResize(()=>{if(autoFit)frameMap();draw()})
  return {
    append({xyz,rgb,position}){
      const geo=new T.BufferGeometry()
      geo.setAttribute('position',new T.BufferAttribute(xyz,3))
      geo.setAttribute('rgb',new T.BufferAttribute(rgb,3,!meta.linear))
      const points=new T.Points(geo,history)
      points.visible=false
      scans.push(points)
      cloud.add(points)
      if(live){
        geo.computeBoundingBox()
        bounds.union(geo.boundingBox.clone().applyMatrix4(cloud.matrix))
        if(position)focus=new T.Vector3().fromArray(position).applyMatrix4(cloud.matrix)
        if(autoFit)frameMap()
        if(following&&focus){
          camera.position.sub(controls.target).add(focus)
          controls.target.copy(focus)
          controls.update()
        }
      }else if(scans.length===1){
        geo.computeBoundingSphere()
        reset()
      }
    },
    follow(enabled){
      if(!enabled){reset(true);return}
      if(!focus)return
      following=true
      autoFit=false
      camera.position.sub(controls.target).add(focus)
      controls.target.copy(focus)
      controls.update()
      draw()
    },
    show(index,highlight){
      if(overlay)overlay.visible=false
      for(let i=current+1;i<=index;i++)scans[i].visible=true
      for(let i=index+1;i<=current;i++)scans[i].visible=false
      current=index
      if(highlight&&current>=0){
        if(!overlay){
          overlay=new T.Points(scans[current].geometry,red)
          overlay.renderOrder=1
          cloud.add(overlay)
        }
        overlay.geometry=scans[current].geometry
        overlay.visible=true
      }
      draw()
    },
    reset,
    dispose(){
      cancelAnimationFrame(rendering)
      controls.dispose()
      world.dispose()
      red.dispose()
      history.dispose()
    }
  }
}
