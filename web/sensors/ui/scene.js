import * as T from './three.module.min.js'
import {orbit} from './orbit.js'

export function createScene(dom,{lens,ratio,bg,append=false}){
  const scene=new T.Scene(),camera=new T.PerspectiveCamera(lens[0],1,lens[1],lens[2])
  const renderer=new T.WebGLRenderer({antialias:true,alpha:bg==null})
  renderer.setPixelRatio(Math.min(devicePixelRatio,ratio))
  if(bg!=null)renderer.setClearColor(bg)
  const canvas=renderer.domElement
  if(append)dom.append(canvas)
  else dom.prepend(canvas)
  camera.up.set(0,0,1)
  function resize(){
    const w=dom.clientWidth,h=dom.clientHeight,scale=renderer.getPixelRatio()
    if(!w||!h)return false
    if(canvas.width!==Math.floor(w*scale)||canvas.height!==Math.floor(h*scale))
      renderer.setSize(w,h,false)
    camera.aspect=w/h
    camera.updateProjectionMatrix()
    return true
  }
  return {scene,camera,renderer,canvas,resize,dom}
}

export function viewport(id,eye,bg){
  const app=createScene(document.getElementById(id),{lens:[48,.02,240],ratio:1.7,bg})
  app.camera.position.fromArray(eye)
  app.camera.lookAt(0,0,0)
  function draw(){
    if(app.resize())app.renderer.render(app.scene,app.camera)
  }
  new ResizeObserver(draw).observe(app.dom)
  return {...app,draw}
}

export function gridTile({width,height,pixels},occupied,unknown){
  const tile=document.createElement('canvas'),ctx=tile.getContext('2d')
  tile.width=width;tile.height=height
  const image=ctx.createImageData(width,height),out=new Uint32Array(image.data.buffer)
  for(let y=0;y<height;y++)for(let x=0;x<width;x++){
    const v=pixels[(height-1-y)*width+x]
    out[y*width+x]=v===0?occupied:v===254?0xffffffff:unknown
  }
  ctx.putImageData(image,0,0)
  return tile
}

export function cloudViewport(id,{eye,bg,grid,angles,range,limits,size,pan=false}){
  const app=viewport(id,eye,bg)
  const {scene,camera,renderer,dom}=app
  const [span,major,minor,z]=grid
  const floor=new T.GridHelper(span,span,major,minor)
  floor.rotation.x=Math.PI/2
  floor.position.z=z
  const geom=new T.BufferGeometry(),color=new T.Color()
  const points=new T.Points(geom,new T.PointsMaterial({size,sizeAttenuation:false,vertexColors:true}))
  points.frustumCulled=points.visible=false
  scene.add(floor,points)
  const view=orbit(renderer.domElement,draw,angles,range,limits,pan)
  const center=new T.Vector3()
  let radius=0
  function draw(){
    const d=radius?radius*Math.max(1,dom.clientHeight/Math.max(1,dom.clientWidth)):4.2
    camera.position.copy(view.eye.position).multiplyScalar(d).add(center)
    camera.quaternion.copy(view.eye.quaternion)
    app.draw()
  }
  function update(data,stride,shade,fit=false){
    points.visible=!!data
    if(!data){radius=0;center.set(0,0,0);return}
    const n=data.length/stride
    if(!geom.attributes.position||geom.attributes.position.count<n){
      geom.dispose()
      for(const key of ['position','color']){
        geom.setAttribute(key,new T.BufferAttribute(new Float32Array(Math.max(n,65536)*3),3))
      }
    }
    const {position,color:colors}=geom.attributes
    for(let i=0,j=0;i<n;i++,j+=stride){
      position.setXYZ(i,data[j],data[j+1],data[j+2])
      shade(color,data,j)
      colors.setXYZ(i,color.r,color.g,color.b)
    }
    position.needsUpdate=colors.needsUpdate=true
    geom.setDrawRange(0,n)
    if(fit){
      const box=new T.Box3().setFromArray(data)
      box.getCenter(center).z=0
      const extent=box.getSize(new T.Vector3())
      radius=Math.max(2,extent.x,extent.y,extent.z)*1.56
    }
  }
  return {scene,renderer,view,draw,update}
}

export function lidar(){
  const app=cloudViewport('cloud',{eye:[3,-5,4],bg:0x101d2f,grid:[24,0x446281,0x233950,-.31],
    angles:[-1.08,.58],range:[.4/4.2,95/4.2],limits:[-1.5,1.55],pan:true,size:2.2})
  app.scene.add(new T.AxesHelper(.45))
  const color=document.getElementById('color')
  document.getElementById('zoomIn')?.addEventListener('click',()=>app.view.zoom(.78))
  document.getElementById('zoomOut')?.addEventListener('click',()=>app.view.zoom(1/.78))
  document.getElementById('reset').onclick=()=>app.view.reset()
  function paint(data,stride){
    const intensity=color.selectedIndex===1&&stride===4
    app.update(data,stride,(c,p,i)=>{
      const v=intensity?Math.sqrt(Math.max(0,p[i+3])/255):(p[i+2]+.45)/2.1
      c.setHSL(.63-.6*T.MathUtils.clamp(v,0,1),.94,.55)
    })
    app.draw()
  }
  app.draw()
  return (data,stride)=>{
    color.onchange=()=>paint(data,stride)
    paint(data,stride)
  }
}
