import * as T from 'three'
import {OrbitControls} from 'three/addons/controls/OrbitControls.js'
import {stage} from '../../shared/renderers/scene.js'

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
      const xyz=new Float32Array(count*3),rgb=new Uint8Array(count*3)
      for(let j=0;j<xyz.length;j+=3,pos+=15){
        xyz[j]=view.getFloat32(pos,true)
        xyz[j+1]=view.getFloat32(pos+4,true)
        xyz[j+2]=view.getFloat32(pos+8,true)
        rgb[j]=bytes[pos+12]
        rgb[j+1]=bytes[pos+13]
        rgb[j+2]=bytes[pos+14]
      }
      onFrame({time:Number(stamp-first)/1e9,xyz,rgb})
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
  const draw=()=>world.draw()
  const transform=a=>new T.Matrix4().compose(new T.Vector3().fromArray(a),
    new T.Quaternion().fromArray(a,3).normalize(),new T.Vector3(1,1,1))
  // Express the original camera_init points in the first optical view. The
  // OpenCV camera looks along +Z with +Y down, WebGL along -Z with +Y up.
  const cloud=new T.Group()
  cloud.matrixAutoUpdate=false
  cloud.matrix.multiplyMatrices(transform(meta.firstPose),transform(meta.bodyFromOptical)).invert()
  cloud.matrix.premultiply(new T.Matrix4().makeRotationX(Math.PI))
  scene.add(cloud)
  camera.up.set(0,1,0)
  const controls=new OrbitControls(camera,canvas)
  controls.addEventListener('change',draw)
  const fov=2*Math.atan(meta.size[1]/(2*meta.intrinsics[1]))*180/Math.PI
  // RGB bytes already contain display-referred sRGB. Keep a single 1 px
  // sample per observation, with no surface shading, quantization or EDL.
  const history=new T.ShaderMaterial({
    vertexShader:`attribute vec3 rgb; varying vec3 tint;
      void main(){tint=rgb;gl_PointSize=1.;gl_Position=projectionMatrix*modelViewMatrix*vec4(position,1.);}`,
    fragmentShader:`varying vec3 tint; void main(){gl_FragColor=vec4(tint,1.);}`
  })
  const red=new T.PointsMaterial({color:0xef2929,size:4/world.renderer.getPixelRatio(),sizeAttenuation:false})
  const scans=[]
  let current=-1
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
    if(overview){
      fit()
    }else{
      camera.position.set(0,0,0)
      const center=scans[0].geometry.boundingSphere.center.clone().applyMatrix4(cloud.matrix)
      controls.target.set(0,0,center.z)
    }
    controls.update()
    draw()
  }
  world.onResize(draw)
  return {
    append({xyz,rgb}){
      const geo=new T.BufferGeometry()
      geo.setAttribute('position',new T.BufferAttribute(xyz,3))
      geo.setAttribute('rgb',new T.BufferAttribute(rgb,3,true))
      const points=new T.Points(geo,history)
      points.visible=false
      scans.push(points)
      cloud.add(points)
      if(scans.length===1){
        geo.computeBoundingSphere()
        reset()
      }
    },
    show(index,highlight){
      if(current>=0)scans[current].material=history
      for(let i=current+1;i<=index;i++)scans[i].visible=true
      for(let i=index+1;i<=current;i++)scans[i].visible=false
      current=index
      if(highlight)scans[current].material=red
      draw()
    },
    reset,
    dispose(){
      controls.dispose()
      world.dispose()
      red.dispose()
      history.dispose()
    }
  }
}
